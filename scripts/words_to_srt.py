#!/usr/bin/env python3
"""words_to_srt.py - turn word timings (voice/words.json) into readable caption cues (SRT or WebVTT).

Input  : [{"w": "word", "s": 0.00, "e": 0.31}, ...]   (seconds, float)
Output : SRT (default) or VTT

Cue rules (all adjustable):
  * at most --max-lines lines of at most --max-chars characters each
  * a cue never spans a pause longer than --gap seconds
  * a cue prefers to end at sentence punctuation (. ! ?) and, when long, at clause punctuation (, ; :)
  * each cue is shown at least --min-dur seconds (extended into the following gap, never overlapping)
  * a cue is never longer than --max-dur seconds
  * lines are balanced (two lines of similar length read faster than one long + one short)

  python3 words_to_srt.py voice/words.json -o out/captions.srt
  python3 words_to_srt.py voice/words.json --max-chars 22 --max-lines 2 -o out/captions-9x16.srt   # vertical
  python3 words_to_srt.py voice/words.json --format vtt -o out/captions.vtt
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SENTENCE_END = (".", "!", "?", "...", '."', '?"', '!"')
CLAUSE_END = (",", ";", ":", "-")


def load_words(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):  # tolerate {"words": [...]}
        data = data.get("words", [])
    words = []
    for i, d in enumerate(data):
        w = str(d.get("w", d.get("word", ""))).strip()
        if not w:
            continue
        s = float(d.get("s", d.get("start")))
        e = float(d.get("e", d.get("end", s + 0.2)))
        if e < s:
            raise SystemExit(f"word {i} ({w!r}) ends before it starts: {s} > {e}")
        words.append({"w": w, "s": s, "e": max(e, s + 0.01)})
    words.sort(key=lambda d: d["s"])
    return words


def text_len(ws: list[dict]) -> int:
    return len(" ".join(d["w"] for d in ws))


def balance_lines(ws: list[dict], max_chars: int, max_lines: int) -> list[str] | None:
    """Split words into <= max_lines lines of <= max_chars, choosing the most even split. None if impossible."""
    tokens = [d["w"] for d in ws]
    if len(" ".join(tokens)) <= max_chars and (max_lines == 1 or len(" ".join(tokens)) <= max_chars * 0.6):
        return [" ".join(tokens)]
    if max_lines == 1:
        return None if len(" ".join(tokens)) > max_chars else [" ".join(tokens)]
    best = None
    for cut in range(1, len(tokens)):
        a = " ".join(tokens[:cut])
        rest = tokens[cut:]
        if len(a) > max_chars:
            break
        if max_lines > 2:
            sub = balance_lines([{"w": t} for t in rest], max_chars, max_lines - 1)
            if sub is None:
                continue
            lines = [a] + sub
        else:
            b = " ".join(rest)
            if len(b) > max_chars:
                continue
            lines = [a, b]
        lens = [len(x) for x in lines]
        # prefer even lines; small bonus for a top line ending on punctuation
        score = max(lens) - min(lens) - (6 if a.endswith(CLAUSE_END + SENTENCE_END) else 0)
        if best is None or score < best[0]:
            best = (score, lines)
    if best is None:
        joined = " ".join(tokens)
        return [joined] if len(joined) <= max_chars else None
    return best[1]


def group_cues(words: list[dict], a) -> list[dict]:
    cues, cur = [], []
    cap = a.max_chars * a.max_lines

    def flush():
        if cur:
            cues.append({"words": list(cur), "s": cur[0]["s"], "e": cur[-1]["e"]})
            cur.clear()

    for i, wd in enumerate(words):
        if cur:
            gap = wd["s"] - cur[-1]["e"]
            too_long = text_len(cur + [wd]) > cap or balance_lines(cur + [wd], a.max_chars, a.max_lines) is None
            too_slow = wd["e"] - cur[0]["s"] > a.max_dur
            if gap > a.gap or too_long or too_slow:
                flush()
        cur.append(wd)
        last = wd["w"]
        n = text_len(cur)
        if last.endswith(SENTENCE_END) and n >= a.min_chars:
            flush()
        elif last.endswith(CLAUSE_END) and n >= cap * 0.6:
            flush()
    flush()

    # Merge a dangling one-word cue into its neighbour when it fits and is close in time.
    merged: list[dict] = []
    for c in cues:
        if merged and len(c["words"]) == 1 and c["s"] - merged[-1]["e"] <= a.gap:
            cand = merged[-1]["words"] + c["words"]
            if balance_lines(cand, a.max_chars, a.max_lines) is not None and cand[-1]["e"] - cand[0]["s"] <= a.max_dur:
                merged[-1] = {"words": cand, "s": cand[0]["s"], "e": cand[-1]["e"]}
                continue
        merged.append(c)

    # Timing: lead-in, minimum duration, no overlaps.
    for i, c in enumerate(merged):
        c["s"] = max(0.0, c["s"] - a.lead)
        nxt = merged[i + 1]["s"] - a.lead if i + 1 < len(merged) else None
        want = max(c["e"] + a.tail, c["s"] + a.min_dur)
        c["e"] = min(want, nxt - 0.04) if nxt is not None else want
        c["e"] = max(c["e"], c["s"] + 0.3)
        c["lines"] = balance_lines(c["words"], a.max_chars, a.max_lines) or [" ".join(d["w"] for d in c["words"])]
    return merged


def ts(t: float, vtt: bool) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    sep = "." if vtt else ","
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def render(cues: list[dict], fmt: str) -> str:
    vtt = fmt == "vtt"
    out = ["WEBVTT", ""] if vtt else []
    for i, c in enumerate(cues, 1):
        if not vtt:
            out.append(str(i))
        out.append(f"{ts(c['s'], vtt)} --> {ts(c['e'], vtt)}")
        out.extend(c["lines"])
        out.append("")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Convert words.json word timings to SRT/VTT caption cues.")
    ap.add_argument("words", help="voice/words.json")
    ap.add_argument("-o", "--out", help="output file (default: stdout)")
    ap.add_argument("--format", choices=["srt", "vtt"], default=None, help="default from --out extension, else srt")
    ap.add_argument("--max-chars", type=int, default=42, help="max characters per line (42 for 16:9, 22-26 for 9:16)")
    ap.add_argument("--max-lines", type=int, default=2)
    ap.add_argument("--min-dur", type=float, default=1.0, help="minimum cue duration in seconds")
    ap.add_argument("--max-dur", type=float, default=6.0, help="maximum cue duration in seconds")
    ap.add_argument("--gap", type=float, default=0.6, help="a pause longer than this always starts a new cue")
    ap.add_argument("--min-chars", type=int, default=12, help="do not end a cue at a full stop before this many chars")
    ap.add_argument("--lead", type=float, default=0.05, help="show a cue this many seconds before its first word")
    ap.add_argument("--tail", type=float, default=0.25, help="keep a cue this many seconds after its last word")
    ap.add_argument("--stats", action="store_true", help="print cue statistics to stderr")
    a = ap.parse_args()

    words = load_words(Path(a.words))
    if not words:
        raise SystemExit("no words found")
    cues = group_cues(words, a)
    fmt = a.format or ("vtt" if a.out and a.out.lower().endswith(".vtt") else "srt")
    text = render(cues, fmt)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    if a.stats or a.out:
        longest = max(len(l) for c in cues for l in c["lines"])
        cps = max(sum(len(l) for l in c["lines"]) / max(0.1, c["e"] - c["s"]) for c in cues)
        print(f"[words_to_srt] {len(words)} words -> {len(cues)} cues, longest line {longest} chars, "
              f"peak {cps:.1f} chars/s{' (above 20: consider shorter lines or slower read)' if cps > 20 else ''}",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
