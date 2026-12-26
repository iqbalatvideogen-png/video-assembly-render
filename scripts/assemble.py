#!/usr/bin/env python3
"""assemble.py - FFmpeg assembly of a finished video from an edit list (edit.json).

What it does, per aspect (16:9 1920x1080, 9:16 1080x1920):
  1. Normalises every clip: trim in/out, fit to the frame (contain | crop | blur fill), fps, yuv420p, SAR 1.
  2. Joins clips with hard cuts and/or crossfades (xfade); holds the last frame if narration runs longer.
  3. Builds the audio: narration (offset, gain) + music bed (looped, ducked under speech with a
     sidechain compressor, faded out) + SFX at absolute times; then two-pass loudnorm to
     -14 LUFS integrated / -1.5 dBTP (configurable).
  4. Captions from voice/words.json -> SRT sidecar (always) and either burned in (ASS with exact
     pixel sizes and safe-area margins), muxed as a soft track, or omitted.
  5. Final H.264 High / AAC 48 kHz MP4 with +faststart, then measures the delivered loudness.

  python3 assemble.py project/edit.json                 # all aspects listed in edit.json
  python3 assemble.py project/edit.json --aspect 9:16 --draft   # fast preview encode
  python3 assemble.py --example > edit.json             # print a commented example edit list

Paths inside edit.json are relative to the edit.json folder.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import words_to_srt as w2s  # noqa: E402

ASPECTS = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
# Caption layout per aspect: font px, max chars/line, bottom margin px (keeps text inside the safe area).
CAPTION_STYLE = {
    "16:9": {"size": 52, "max_chars": 42, "margin_v": 110, "margin_h": 160},
    "9:16": {"size": 64, "max_chars": 24, "margin_v": 240, "margin_h": 90},  # band y ~1530-1680, above the 220 px UI zone
}

EXAMPLE = {
    "name": "my-video",
    "fps": 30,
    "clips": [
        {"id": "S01", "src": {"16:9": "scenes/s01-16x9.mp4", "9:16": "scenes/s01-9x16.mp4"}, "in": 0, "out": 6.5},
        {"id": "S02", "src": "scenes/s02.mp4", "fit": "blur", "in": 0, "out": 4.0,
         "transition": {"type": "fade", "duration": 0.5}},
    ],
    "narration": {"file": "voice/voice.wav", "offset": 0.0, "gain_db": 0},
    "music": {"file": "audio/music.wav", "gain_db": -16, "duck_db": -9, "loop": True, "fade_out": 2.0},
    "sfx": [{"file": "audio/sfx/whoosh.wav", "t": 6.3, "gain_db": -10}],
    "captions": {"words": "voice/words.json", "mode": "burn", "offset": 0.0},
    "loudness": {"lufs": -14, "true_peak": -1.5},
    "aspects": ["16:9", "9:16"],
    "out_dir": "out",
}

XFADE_TYPES = {"fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "slideleft", "slideright",
               "smoothleft", "smoothright", "circleopen", "circleclose", "radial", "zoomin"}


def run(cmd: list[str], cwd: Path | None = None, capture: bool = False) -> str:
    p = subprocess.run(cmd, cwd=cwd, text=True, stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.PIPE)
    if p.returncode != 0:
        sys.stderr.write(" ".join(cmd) + "\n" + (p.stderr or "")[-3000:] + "\n")
        raise SystemExit(f"ffmpeg step failed (exit {p.returncode})")
    return (p.stdout or "") + (p.stderr or "")


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                          "-of", "json", str(path)], text=True, capture_output=True)
    if out.returncode != 0:
        raise SystemExit(f"cannot read media: {path}\n{out.stderr}")
    d = json.loads(out.stdout)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    return {"duration": float(d["format"].get("duration", 0)), "w": v.get("width"), "h": v.get("height"),
            "has_audio": any(s.get("codec_type") == "audio" for s in d.get("streams", []))}


def fit_filter(fit: str, W: int, H: int) -> str:
    if fit == "crop":
        return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if fit == "stretch":
        return f"scale={W}:{H}"
    if fit == "blur":
        return (f"split=2[bg][fg];[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"gblur=sigma=40,eq=brightness=-0.08:saturation=0.85[bgb];"
                f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2")
    return f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black"


def resolve_src(clip: dict, aspect: str, base: Path) -> tuple[Path, bool]:
    """Returns (file, native) where native=False means it was made for the other aspect."""
    src = clip["src"]
    if isinstance(src, str):
        return (base / src).resolve(), False
    if aspect in src:
        return (base / src[aspect]).resolve(), True
    other = next(iter(src.values()))
    return (base / other).resolve(), False


def normalise_clips(edit: dict, aspect: str, base: Path, tmp: Path, fps: float, vq: list[str]) -> list[dict]:
    W, H = ASPECTS[aspect]
    segs = []
    for i, c in enumerate(edit["clips"]):
        f, native = resolve_src(c, aspect, base)
        if not f.exists():
            raise SystemExit(f"clip {c.get('id', i)}: file not found: {f}")
        info = probe(f)
        t_in = float(c.get("in", 0))
        t_out = float(c["out"]) if c.get("out") is not None else info["duration"]
        if t_out <= t_in:
            raise SystemExit(f"clip {c.get('id', i)}: out ({t_out}) must be after in ({t_in})")
        if t_out > info["duration"] + 0.05:
            print(f"  ! clip {c.get('id', i)}: out={t_out}s beyond source length {info['duration']:.2f}s; last frame held",
                  file=sys.stderr)
        dur = t_out - t_in
        same_shape = info["w"] and info["h"] and abs(info["w"] / info["h"] - W / H) < 0.01
        fit = c.get("fit") or ("contain" if same_shape else "blur")
        vf = f"{fit_filter(fit, W, H)},fps={fps},setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration={dur}"
        seg = tmp / f"seg_{i:03d}.mp4"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t_in), "-i", str(f), "-t", str(dur),
             "-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-an", *vq, "-t", str(dur), str(seg)])
        segs.append({"file": seg, "dur": dur, "id": c.get("id", f"#{i}"), "transition": c.get("transition"),
                     "fit": fit, "native": bool(native or same_shape)})
    return segs


def join_clips(segs: list[dict], tmp: Path, fps: float, vq: list[str]) -> tuple[Path, float]:
    """Hard cuts via concat, crossfades via xfade. Transition belongs to the incoming clip."""
    out = tmp / "picture.mp4"
    has_fades = any(s["transition"] and s["transition"].get("type", "cut") != "cut" for s in segs[1:])
    if not has_fades:
        lst = tmp / "concat.txt"
        lst.write_text("".join(f"file '{s['file'].name}'\n" for s in segs))
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst.name,
             "-c", "copy", out.name], cwd=tmp)
        return out, sum(s["dur"] for s in segs)
    inputs, parts = [], []
    for i, s in enumerate(segs):
        inputs += ["-i", s["file"].name]
        # xfade and concat must see identical timebases, so put every input on the same clock first
        parts.append(f"[{i}:v]fps={fps},setpts=PTS-STARTPTS,settb=AVTB[v{i}]")
    label = "[v0]"
    timeline = segs[0]["dur"]
    for i, s in enumerate(segs[1:], start=1):
        tr = s["transition"] or {"type": "cut"}
        typ = tr.get("type", "cut")
        nxt = f"[x{i}]"
        if typ == "cut":
            # Hard cut inside a crossfade chain: use the concat filter. (xfade with a duration of
            # one frame or less silently truncates the rest of the chain, so never fake a cut with it.)
            parts.append(f"{label}[v{i}]concat=n=2:v=1:a=0,settb=AVTB{nxt}")
            label = nxt
            timeline += s["dur"]
            continue
        if typ not in XFADE_TYPES:
            raise SystemExit(f"clip {s['id']}: unknown transition {typ!r}; use one of {sorted(XFADE_TYPES)}")
        d = float(tr.get("duration", 0.5))
        d = max(2.0 / fps, min(d, s["dur"] / 2, segs[i - 1]["dur"] / 2))
        offset = timeline - d
        parts.append(f"{label}[v{i}]xfade=transition={typ}:duration={d:.4f}:offset={offset:.4f}{nxt}")
        label = nxt
        timeline = offset + s["dur"]
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(parts),
         "-map", label, *vq, out.name], cwd=tmp)
    return out, timeline


def db(x: float) -> str:
    return f"{float(x):+.2f}dB"


def build_audio(edit: dict, base: Path, tmp: Path, total: float) -> Path | None:
    inputs, chains, mix = [], [], []
    n = 0
    narr = edit.get("narration")
    music = edit.get("music")
    if narr:
        f = (base / narr["file"]).resolve()
        inputs += ["-i", str(f)]
        off = int(round(float(narr.get("offset", 0)) * 1000))
        chains.append(f"[{n}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={off}|{off},"
                      f"volume={db(narr.get('gain_db', 0))},asplit=2[narr][sc]")
        mix.append("[narr]")
        n += 1
    if music:
        f = (base / music["file"]).resolve()
        if music.get("loop", True):
            inputs += ["-stream_loop", "-1"]
        inputs += ["-i", str(f)]
        fo = float(music.get("fade_out", 2.0))
        chain = (f"[{n}:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{total:.3f},asetpts=N/SR/TB,"
                 f"volume={db(music.get('gain_db', -16))},afade=t=in:d={float(music.get('fade_in', 0.8))},"
                 f"afade=t=out:st={max(0, total - fo):.3f}:d={fo}")
        if narr and music.get("duck_db", -9) < 0:
            # ratio chosen so speech at typical level pulls the bed down by about duck_db
            depth = abs(float(music.get("duck_db", -9)))
            ratio = min(20.0, 1 + depth / 3)
            chains.append(chain + "[mus]")
            chains.append(f"[mus][sc]sidechaincompress=threshold=0.02:ratio={ratio:.2f}:attack=15:release=350:"
                          f"knee=4[duck]")
            mix.append("[duck]")
        else:
            chains.append(chain + "[mus]")
            mix.append("[mus]")
            if narr:
                chains.append("[sc]anullsink")
        n += 1
    elif narr:
        chains.append("[sc]anullsink")
    for k, s in enumerate(edit.get("sfx", [])):
        f = (base / s["file"]).resolve()
        inputs += ["-i", str(f)]
        d = int(round(float(s["t"]) * 1000))
        chains.append(f"[{n}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={d}|{d},"
                      f"volume={db(s.get('gain_db', -10))}[fx{k}]")
        mix.append(f"[fx{k}]")
        n += 1
    if not mix:
        return None
    chains.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=longest,"
                  f"apad=whole_dur={total:.3f},atrim=0:{total:.3f}[mix]")
    raw = tmp / "mix.wav"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(chains),
         "-map", "[mix]", "-ar", "48000", "-c:a", "pcm_s24le", str(raw)])
    return raw


def loudnorm(raw: Path, tmp: Path, lufs: float, tp: float) -> tuple[Path, dict]:
    target = f"I={lufs}:TP={tp}:LRA=11"
    txt = run(["ffmpeg", "-hide_banner", "-y", "-i", str(raw), "-af", f"loudnorm={target}:print_format=json",
               "-f", "null", "-"], capture=True)
    m = json.loads(re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", txt, re.S)[-1])
    out = tmp / "master.wav"
    af = (f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
          f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000")
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-af", af, "-ar", "48000",
         "-c:a", "pcm_s24le", str(out)])
    return out, m


def measure(path: Path) -> dict:
    txt = run(["ffmpeg", "-hide_banner", "-y", "-i", str(path), "-map", "0:a:0", "-af",
               "loudnorm=print_format=json", "-f", "null", "-"], capture=True)
    m = json.loads(re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", txt, re.S)[-1])
    return {"lufs": float(m["input_i"]), "true_peak": float(m["input_tp"])}


def make_captions(edit: dict, base: Path, aspect: str, srt_out: Path, tmp: Path) -> Path | None:
    cap = edit.get("captions") or {}
    if not cap.get("words") or cap.get("mode", "burn") == "none" and not cap.get("sidecar", True):
        return None
    st = CAPTION_STYLE[aspect]
    words = w2s.load_words((base / cap["words"]).resolve())
    off = float(cap.get("offset", 0))
    for wd in words:
        wd["s"] += off
        wd["e"] += off
    ns = argparse.Namespace(max_chars=int(cap.get("max_chars", st["max_chars"])), max_lines=int(cap.get("max_lines", 2)),
                            min_dur=float(cap.get("min_dur", 1.0)), max_dur=float(cap.get("max_dur", 6.0)),
                            gap=float(cap.get("gap", 0.6)), min_chars=12, lead=0.05, tail=0.25)
    cues = w2s.group_cues(words, ns)
    srt_out.write_text(w2s.render(cues, "srt"), encoding="utf-8")
    if cap.get("mode", "burn") != "burn":
        return None
    W, H = ASPECTS[aspect]
    size = int(cap.get("font_size", st["size"]))
    font = cap.get("font", "DejaVu Sans")
    ass = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        # white text, black outline, soft shadow; BorderStyle 1 keeps the picture visible behind the words
        f"Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(2, size // 16)},{max(1, size // 32)},2,{st['margin_h']},{st['margin_h']},{st['margin_v']},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    def at(t):
        cs = int(round(t * 100))
        h, cs = divmod(cs, 360000)
        m, cs = divmod(cs, 6000)
        s, cs = divmod(cs, 100)
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

    for c in cues:
        text = "\\N".join(l.replace("{", "(").replace("}", ")") for l in c["lines"])
        ass.append(f"Dialogue: 0,{at(c['s'])},{at(c['e'])},Cap,,0,0,0,,{text}")
    p = tmp / "captions.ass"
    p.write_text("\n".join(ass) + "\n", encoding="utf-8")
    return p


def assemble_aspect(edit: dict, aspect: str, base: Path, args) -> dict:
    W, H = ASPECTS[aspect]
    fps = float(edit.get("fps", 30))
    crf = 28 if args.draft else int(edit.get("crf", 18))
    preset = "veryfast" if args.draft else edit.get("preset", "medium")
    vq = ["-c:v", "libx264", "-preset", "veryfast" if args.draft else "fast", "-crf", str(min(crf, 16) if not args.draft else 26),
          "-pix_fmt", "yuv420p", "-r", str(fps)]
    out_dir = (base / edit.get("out_dir", "out")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = aspect.replace(":", "x")
    name = edit.get("name", "video")
    final = out_dir / f"{name}-{tag}{'-draft' if args.draft else ''}.mp4"
    srt = out_dir / f"{name}-{tag}.srt"
    tmp = Path(tempfile.mkdtemp(prefix=f"assemble_{tag}_"))
    try:
        print(f"[{aspect}] normalising {len(edit['clips'])} clips", file=sys.stderr)
        segs = normalise_clips(edit, aspect, base, tmp, fps, vq)
        for s in segs:
            if not s["native"]:
                print(f"  - {s['id']}: source is not {aspect}; fitted with '{s['fit']}'", file=sys.stderr)
        picture, total = join_clips(segs, tmp, fps, vq)
        narr = edit.get("narration")
        if narr:
            nd = probe((base / narr["file"]).resolve())["duration"] + float(narr.get("offset", 0))
            if nd > total + 0.05:
                hold = nd - total + float(edit.get("tail_hold", 0.5))
                print(f"  ! narration ends at {nd:.2f}s but picture ends at {total:.2f}s: holding last frame {hold:.2f}s",
                      file=sys.stderr)
                held = tmp / "picture_held.mp4"
                run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(picture), "-vf",
                     f"tpad=stop_mode=clone:stop_duration={hold:.3f}", *vq, str(held)])
                picture, total = held, total + hold
        print(f"[{aspect}] picture {total:.2f}s; mixing audio", file=sys.stderr)
        raw = build_audio(edit, base, tmp, total)
        master, pre = (None, None)
        if raw:
            ld = edit.get("loudness", {})
            master, pre = loudnorm(raw, tmp, float(ld.get("lufs", -14)), float(ld.get("true_peak", -1.5)))
        ass = make_captions(edit, base, aspect, srt, tmp)
        cap_mode = (edit.get("captions") or {}).get("mode", "burn") if edit.get("captions") else "none"
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(picture)]
        if master:
            cmd += ["-i", str(master)]
        if cap_mode == "soft" and srt.exists():
            cmd += ["-i", str(srt)]
        vf = ["format=yuv420p"]
        if ass:
            vf.insert(0, f"ass={ass.name}")
        cmd += ["-vf", ",".join(vf), "-map", "0:v:0"]
        if master:
            cmd += ["-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        if cap_mode == "soft" and srt.exists():
            cmd += ["-map", f"{2 if master else 1}:s:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
        cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
                "-r", str(fps), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-movflags", "+faststart", "-t", f"{total:.3f}", str(final)]
        print(f"[{aspect}] final encode -> {final}", file=sys.stderr)
        run(cmd, cwd=tmp)
        info = probe(final)
        report = {"aspect": aspect, "file": str(final), "duration": round(info["duration"], 3),
                  "size": f"{info['w']}x{info['h']}", "captions": cap_mode,
                  "srt": str(srt) if srt.exists() else None}
        if master:
            report["loudness"] = measure(final)
        return report
    finally:
        if args.keep_temp:
            print(f"  temp kept: {tmp}", file=sys.stderr)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Assemble scene clips + narration + music + SFX + captions into final MP4s.")
    ap.add_argument("edit", nargs="?", help="edit.json")
    ap.add_argument("--aspect", default=None, help="only this aspect (16:9 or 9:16)")
    ap.add_argument("--draft", action="store_true", help="fast low-quality encode for review")
    ap.add_argument("--keep-temp", action="store_true", help="keep intermediate files for debugging")
    ap.add_argument("--example", action="store_true", help="print an example edit.json and exit")
    args = ap.parse_args()
    if args.example:
        print(json.dumps(EXAMPLE, indent=2))
        return 0
    if not args.edit:
        ap.error("edit.json is required (or use --example)")
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} not found on PATH")
    path = Path(args.edit).resolve()
    edit = json.loads(path.read_text(encoding="utf-8"))
    if not edit.get("clips"):
        raise SystemExit("edit.json has no clips")
    aspects = [args.aspect.replace("x", ":")] if args.aspect else edit.get("aspects", ["16:9"])
    reports = [assemble_aspect(edit, a, path.parent, args) for a in aspects]
    target = edit.get("loudness", {}).get("lufs", -14)
    ok = True
    for r in reports:
        ld = r.get("loudness")
        if ld and (abs(ld["lufs"] - target) > 1.0 or ld["true_peak"] > edit.get("loudness", {}).get("true_peak", -1.5) + 0.5):
            r["warning"] = "loudness outside target tolerance (+-1 LU, TP +0.5 dB)"
            ok = False
    print(json.dumps({"ok": ok, "outputs": reports}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
