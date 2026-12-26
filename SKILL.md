---
name: video-assembly-render
description: "Assembles finished videos with FFmpeg from an edit list: concatenates scene clips with hard cuts or crossfades, fits clips to 16:9 and 9:16 (contain, crop or blurred fill), lays narration, a music bed ducked under speech and timed SFX, masters loudness to -14 LUFS / -1.5 dBTP with two-pass loudnorm, and makes captions from word timings (words.json to SRT with line and duration limits), either burned in inside the safe area or muxed as a soft track. Outputs final H.264/AAC MP4s plus SRT sidecars and a JSON report. Use when the user says \"assemble the video\", \"put it all together\", \"final render\", \"export\", \"add captions\", \"burn subtitles\", \"mix the voiceover and music\", \"make the vertical version\", \"concatenate clips\", \"ffmpeg edit\", or when scenes and narration are approved and need to become out/*.mp4."
---

# Video Assembly & Render

Turns approved pieces (scene clips, narration, music, SFX, word timings) into delivery files in both aspects with one command. The edit lives in a small JSON file, so every change is a reproducible re-render, not a manual timeline session.

## When to use

- All scenes for a video (or a sample) are rendered and the narration is approved.
- The user wants the vertical cut of a landscape edit, or the reverse.
- Captions must be generated, restyled or burned in.
- Loudness, ducking or SFX timing must be fixed in a delivered file.

## When not to use

- Rendering scene HTML to clips: `deterministic-canvas-engine`. Manim scenes: `manim-animation-engine`.
- Choosing SFX, music and the emotional mix: `sound-design-mix` decides; this skill executes the mix it specifies.
- Writing or recording the narration: `voiceover-direction`.
- Final QA sign-off: `video-quality-review` (this skill produces the measurements it needs).
- Titles, thumbnails and uploading: `youtube-publishing-kit`.

## Inputs

- `storyboard/shots.json` (order and timing of scenes) and the rendered clips per aspect.
- `voice/voice.wav` (48 kHz) and `voice/words.json`.
- Optional: `audio/music.*`, `audio/sfx/*`, events JSON from scene renders, the mix plan from `sound-design-mix`.
- `brief.md`: aspects, caption policy (burned / soft / none), video name.

Ask once, batched, if missing: caption mode, which aspects, music on or off.

Tools: FFmpeg 6+ with libx264, libass (`ffmpeg -filters | grep ass`), Python 3.10+. Fonts: the burn-in font must be installed (default `DejaVu Sans`; set `captions.font`).

## Workflow

1. **Build the edit list.** Copy `templates/edit.json` to `<project>/edit.json`. One clip entry per shot group in story order: `src` per aspect, `in`/`out` seconds, optional `transition`. Set narration offset (usually 0), music file and gain, SFX from scene `events` files, caption mode.
2. **Check durations.** The picture length must cover narration plus 0.5-1.0 s tail. The script holds the last frame if narration runs longer and prints a warning; treat the warning as a note to extend the last shot, not as a final fix.
3. **Draft render.** `python3 scripts/assemble.py edit.json --draft` (fast, CRF 28). Watch the joins at normal speed with sound. Check caption breaks in the SRT.
4. **Approval gate (first full scene or full cut).** Show `out/<name>-16x9-draft.mp4` (and 9:16), the SRT and the JSON loudness report. Ask: "Approve this cut for final render?" Record in `brief.md` under `## Decisions`.
5. **Final render.** `python3 scripts/assemble.py edit.json`. The report must show `"ok": true` (integrated loudness within 1 LU of target, true peak at or below target + 0.5 dB).
6. **Hand off** `out/<name>-16x9.mp4`, `out/<name>-9x16.mp4`, `out/<name>-*.srt` to `video-quality-review` and `youtube-publishing-kit`.

Test the toolchain on any new machine first: `bash scripts/make_test_assets.sh /tmp/asmtest && python3 scripts/assemble.py /tmp/asmtest/edit.json`.

## Method

### 1. Edit list schema (`edit.json`)

| Key | Meaning |
|---|---|
| `name`, `fps`, `aspects`, `out_dir` | output naming, frame rate (match the scenes, usually 30), which aspects |
| `clips[]` | `id`, `src` (string, or `{"16:9": path, "9:16": path}`), `in`, `out`, `fit` (`contain`/`crop`/`blur`/`stretch`), `transition` `{type, duration}` on the incoming clip |
| `narration` | `file`, `offset` s, `gain_db` |
| `music` | `file`, `gain_db` (-14 to -20 before ducking), `duck_db` (-9 house default), `loop`, `fade_in`, `fade_out` |
| `sfx[]` | `file`, `t` absolute seconds, `gain_db` |
| `captions` | `words`, `mode` (`burn`/`soft`/`none`), `offset`, optional `max_chars`, `max_lines`, `font`, `font_size` |
| `loudness` | `lufs` (-14), `true_peak` (-1.5) |

`python3 scripts/assemble.py --example` prints a filled example.

### 2. Cuts and transitions

- Inside an act the default is the hard cut. Between acts, use the motivated transition named in `shots.json` (`transition`): match cuts and push-throughs are built inside the scene renders, so assemble them as hard cuts; whips and wipes use `wipeleft`/`slideleft` 0.2-0.35 s. Crossfades (`fade`, 0.3-0.6 s) only for time passing; `fadeblack` 0.5-0.8 s only for the final out. Never fade between acts by default.
- Cut on action or on a word boundary: set `out` so the cut lands 0.05-0.15 s before the first word of the next beat; the image change then motivates the sentence.
- A crossfade overlaps two clips, so the timeline gets shorter by its duration. Render scenes with 0.5 s handles (extra frames at both ends) when crossfades are planned.
- Fit for the other aspect: `blur` (blurred, darkened copy behind a contained image) for footage and diagrams that must stay whole; `crop` only when the subject is centred. Native 9:16 renders always beat fitted ones; the script reports every fitted clip.

### 3. Audio

- Order: narration first (it defines the timeline), then music, then SFX.
- Ducking: a sidechain compressor keyed by the narration pulls music down about `duck_db` while speech plays (attack 15 ms, release 350 ms), so the bed breathes back up in pauses.
- Music bed level before ducking -16 dB relative to narration is a good start; -20 dB for dense explanations, -12 dB for montage without speech.
- SFX: -8 to -14 dB; place at the contact frame (the scene `events` time), not at motion start.
- Mastering: two-pass `loudnorm` (measure, then linear correction) to -14 LUFS integrated, -1.5 dBTP, LRA 11. The final file is measured again and reported.

### 4. Captions

- `scripts/words_to_srt.py` groups words into cues: max 42 chars per line (16:9) or 24 (9:16), max 2 lines, breaks at pauses over 0.6 s and at sentence ends, min 1.0 s and max 6 s per cue, balanced line lengths, no overlaps. It reports the peak reading speed; above 20 chars/s, shorten lines or ask `voiceover-direction` for a slower read.
- Burned captions are rendered through an ASS file with exact pixel sizes: 52 px (16:9) or 64 px (9:16), white, black outline, bottom margin 110 px / 240 px. They then occupy the library's caption band (16:9 about y 850-970; 9:16 about y 1530-1680), inside the safe area and above the 220 px platform UI zone on Shorts. Scenes must keep focal objects out of that band (`deterministic-canvas-engine`, `readcheck.py --cc-band`); if a caption covers the focal object, move the object in the scene, do not move the band per shot.
- Silent demos (no narration) take their captions from a hand-timed `cc.srt` instead of `words.json`; `tools/make_demo.py` burns them with the same band.
- An SRT sidecar is always written (`out/<name>-<aspect>.srt`) for platform upload, even when burned.
- Style skills that draw their own on-screen captions (kinetic type, avatar host) set `captions.mode` to `none` to avoid double text.

### 5. Encoding

H.264 High, CRF 18, preset medium, yuv420p, BT.709 tags, AAC 192 kb/s 48 kHz, `+faststart`. Intermediates are CRF 16 so the final encode is the only lossy step that matters. For upload size limits raise CRF to 20-22, never lower the resolution.

## Quality checklist

- [ ] Report `"ok": true`; integrated loudness -14 +-1 LU; true peak at or below -1.5 dBTP.
- [ ] Both aspects present, 1920x1080 and 1080x1920, same duration (+-1 frame).
- [ ] Frame count equals duration x fps (`ffprobe -count_frames`), so no clip was dropped from a filter chain.
- [ ] Watched every join at normal speed with sound; no flash frames, no repeated action.
- [ ] Narration never cut: last word ends at least 0.5 s before the end.
- [ ] Captions: no line over the limit, at most 2 lines, cues 1-6 s, inside the caption band, never over the focal object, peak reading speed at or under 20 chars/s; `.srt` sidecar written.
- [ ] Act changes use the planned transition; no default fades between acts.
- [ ] Music audible in pauses and clearly under speech.
- [ ] Every third-party audio file listed in `review/credits.md`.

## Common mistakes

- Treating the requested model or render length as the actual length. Always use ffprobe values (the script does).
- Fitting a 16:9 clip into 9:16 with `contain` on black: a tiny strip in a tall frame. Use `blur` or render natively.
- Music mastered loud and then ducked: speech fights the bed. Lower `gain_db` first, keep `duck_db` near -9.
- Burning captions in a style that already has on-screen text, producing two overlapping text layers.
- Fixing a sync problem by stretching audio. Move the cut (`in`/`out`) instead.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Output shorter than expected, frames missing | A filter chain dropped frames. The script normalises every input with `fps,setpts,settb` and uses `concat` (not a 1-frame xfade) for cuts inside crossfade chains. Check `--keep-temp` intermediates with `ffprobe -count_frames`. |
| `timebase do not match` | Inputs with different timebases reached `xfade`; keep the normalisation step if editing the script. |
| `No such filter: 'ass'` | FFmpeg built without libass. Install a full build, or use `captions.mode: "soft"`. |
| Captions in the wrong font | Font not installed. `fc-list | grep -i <font>`; set `captions.font` to an installed family. |
| Report says loudness off target | Very short or mostly silent audio, or clipping SFX. Lower SFX gain, re-run. |
| Narration longer than picture | Extend the last clip `out` or add a closing shot; the frame hold is a fallback. |
| Music ends early | Set `"loop": true` or supply a longer bed. |
| Draft is fine, final slow | Final uses preset medium and CRF 18; that is expected. Use `--aspect` to render one aspect. |

## Works with

- Receives from: `deterministic-canvas-engine`, `manim-animation-engine`, `ai-video-model-prompting` (clips), `voiceover-direction` (voice.wav, words.json), `sound-design-mix` (music, SFX, mix plan), `storyboard-shot-planning` (order and timing).
- Hands off to: `video-quality-review` (files + JSON report), `youtube-publishing-kit` (MP4s, SRT for upload).
- Orchestrated by: `video-explainer`.

Details: `references/ffmpeg-recipes.md` (filter graphs, manual one-liners, platform specs). Example: `examples/two-aspect-assembly.md`.
