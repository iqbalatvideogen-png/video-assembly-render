# Video Assembly & Render

> FFmpeg assembly: scenes + narration + music + SFX + burned or soft captions, dual aspect, final encode.

Part of the **[AI Video Production Skills](https://github.com/iqbalatvideogen-png/AI-Video-Production-Skills)** library (Engines (technical)). Version 1.2.0.

Assembles finished videos with FFmpeg from an edit list: concatenates scene clips with hard cuts or crossfades, fits clips to 16:9 and 9:16 (contain, crop or blurred fill), lays narration, a music bed ducked under speech and timed SFX, masters loudness to -14 LUFS / -1.5 dBTP with two-pass loudnorm, and makes captions from word timings (words.json to SRT with line and duration limits), either burned in inside the safe area or muxed as a soft track. Outputs final H.264/AAC MP4s plus SRT sidecars and a JSON report. Use when the user says "assemble the video", "put it all together", "final render", "export", "add captions", "burn subtitles", "mix the voiceover and music", "make the vertical version", "concatenate clips", "ffmpeg edit", or when scenes and narration are approved and need to become out/*.mp4.

## Install

Claude Code (personal skills folder):

```bash
git clone https://github.com/iqbalatvideogen-png/video-assembly-render.git ~/.claude/skills/video-assembly-render
```

Project-only install: clone into `<your-project>/.claude/skills/video-assembly-render` instead.

Claude.ai / Claude Desktop: download this repo as a ZIP and upload it under Settings → Capabilities → Skills.

Check: start Claude Code and ask *"What skills do you have for video?"*. `video-assembly-render` should be listed.

## Use

Just describe what you want; Claude loads the skill when the request matches. You can also name it:

```text
Use the video-assembly-render skill to ...
```

For the full idea-to-video pipeline, also install `video-explainer`, which routes between all skills in the library.

## What's inside

```text
SKILL.md
VERSION
examples/
  two-aspect-assembly.md
references/
  ffmpeg-recipes.md
scripts/
  assemble.py
  make_test_assets.sh
  words_to_srt.py
templates/
  edit.json
```

## Requirements

See the *Inputs* and *Workflow* sections of [SKILL.md](SKILL.md). Typical tools: Python 3.10+, Node 18+, FFmpeg, Playwright (Chromium) for code-rendered styles. Narration uses your own recorded voice or ElevenLabs (API key in the `ELEVENLABS_API_KEY` environment variable, never in chat).

## Credits

Original skill. Technique research drew on the MIT-licensed [DoorlessAI explainer-video](https://github.com/doorlessai/explainer-video) and [stickman-video-director](https://github.com/doorlessai/stickman-video-director) projects; no code or text was copied from them.

## License

MIT. See [LICENSE](LICENSE).
