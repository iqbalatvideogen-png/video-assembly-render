# Worked example: assembling a 4-scene explainer in both aspects

## Request

> "All four scenes are rendered and the voiceover is approved. Put it together with the music bed, the pop sounds where the pins land, and captions burned in. I need YouTube and a Shorts version."

## Edit list produced (`edit.json`, excerpt)

```json
{
  "name": "parcel-queues",
  "fps": 30,
  "aspects": ["16:9", "9:16"],
  "clips": [
    {"id": "S01", "src": {"16:9": "scenes/S01/out/S01-16x9.mp4", "9:16": "scenes/S01/out/S01-9x16.mp4"}, "in": 0, "out": 4.1},
    {"id": "S02", "src": {"16:9": "scenes/S02/out/S02-16x9.mp4", "9:16": "scenes/S02/out/S02-9x16.mp4"}, "in": 0.5, "out": 9.0,
     "transition": {"type": "fade", "duration": 0.5}},
    {"id": "S03", "src": {"16:9": "scenes/S03/out/S03-16x9.mp4", "9:16": "scenes/S03/out/S03-9x16.mp4"}, "in": 0, "out": 7.2},
    {"id": "S04", "src": "scenes/S04/out/S04-16x9.mp4", "fit": "blur", "in": 0, "out": 6.0,
     "transition": {"type": "fadeblack", "duration": 0.6}}
  ],
  "narration": {"file": "voice/voice.wav", "offset": 0.0},
  "music": {"file": "audio/music/bed-calm.wav", "gain_db": -17, "duck_db": -9, "loop": true, "fade_out": 2.0},
  "sfx": [
    {"file": "audio/sfx/pin.wav", "t": 4.62, "gain_db": -11},
    {"file": "audio/sfx/pin.wav", "t": 6.62, "gain_db": -11},
    {"file": "audio/sfx/pin.wav", "t": 8.12, "gain_db": -11}
  ],
  "captions": {"words": "voice/words.json", "mode": "burn"}
}
```

Reasoning recorded with it:
- S02 starts 0.5 s in (`in: 0.5`) to drop a handle; the 0.5 s crossfade marks the move from "one parcel" to "the network".
- S03 -> S04 is a dip to black because S04 is the conclusion chapter.
- S04 had no native vertical render, so it uses a blurred fill; flagged for `video-quality-review` to decide whether a native 9:16 render is worth it.
- SFX times come from `audio/events-S02.json` (scene time) plus the S02 timeline start.

## Commands

```
python3 scripts/assemble.py edit.json --draft          # review joins, captions, mix
python3 scripts/assemble.py edit.json                  # finals
```

## Report excerpt

```json
{"ok": true, "outputs": [
  {"aspect": "16:9", "file": "out/parcel-queues-16x9.mp4", "duration": 25.2, "size": "1920x1080", "captions": "burn", "loudness": {"lufs": -14.0, "true_peak": -2.1}},
  {"aspect": "9:16", "file": "out/parcel-queues-9x16.mp4", "duration": 25.2, "size": "1080x1920", "captions": "burn", "loudness": {"lufs": -14.0, "true_peak": -2.1}}
]}
```

Gate message: "Final cut ready in both aspects, loudness on target, SRTs in `out/`. One vertical shot (S04) is a blurred fill of the landscape render. Approve for QA?"
