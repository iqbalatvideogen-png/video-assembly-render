# FFmpeg recipes

Manual equivalents of what `assemble.py` does, for one-off fixes and debugging. All examples assume 30 fps, 48 kHz.

## Probe

```
ffprobe -v error -count_frames -show_entries stream=codec_name,width,height,nb_read_frames,r_frame_rate -show_entries format=duration -of compact out/video-16x9.mp4
ffmpeg -i out/video-16x9.mp4 -map 0:a -af loudnorm=print_format=json -f null - 2>&1 | tail -12
```

## Normalise a clip (trim, fit, frame rate)

```
ffmpeg -ss 1.5 -i in.mp4 -t 4 -filter_complex "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30,setsar=1,format=yuv420p[v]" -map "[v]" -an -c:v libx264 -crf 16 seg.mp4
```

Blur fill for 16:9 footage in a 9:16 frame:

```
-filter_complex "[0:v]split=2[bg][fg];[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=40,eq=brightness=-0.08[b];[fg]scale=1080:1920:force_original_aspect_ratio=decrease[f];[b][f]overlay=(W-w)/2:(H-h)/2"
```

## Join

Hard cuts only (identical encoding parameters): concat demuxer, no re-encode.

```
printf "file 'a.mp4'\nfile 'b.mp4'\n" > list.txt
ffmpeg -f concat -safe 0 -i list.txt -c copy joined.mp4
```

Crossfade A (4 s) into B with 0.5 s overlap: offset = 4 - 0.5.

```
ffmpeg -i a.mp4 -i b.mp4 -filter_complex "[0:v]fps=30,setpts=PTS-STARTPTS,settb=AVTB[a];[1:v]fps=30,setpts=PTS-STARTPTS,settb=AVTB[b];[a][b]xfade=transition=fade:duration=0.5:offset=3.5[v]" -map "[v]" out.mp4
```

Pitfalls found while testing:
- `xfade` with a duration of one frame or less silently drops the rest of the chain (output stops early). Use `concat` for cuts inside a chain.
- `fps` changes the timebase to 1/fps; put `settb=AVTB` after it, and after `concat`, so every `xfade` input matches.

## Audio mix

```
ffmpeg -i voice.wav -stream_loop -1 -i music.wav -i sfx.wav -filter_complex "
[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[v][sc];
[1:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:60,volume=-16dB,afade=t=out:st=58:d=2[m];
[m][sc]sidechaincompress=threshold=0.02:ratio=4:attack=15:release=350[duck];
[2:a]adelay=12300|12300,volume=-10dB[fx];
[v][duck][fx]amix=inputs=3:normalize=0:duration=longest,atrim=0:60[mix]" -map "[mix]" mix.wav
```

Two-pass loudness:

```
ffmpeg -i mix.wav -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null -     # read input_i, input_tp, input_lra, input_thresh, target_offset
ffmpeg -i mix.wav -af loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=..:measured_TP=..:measured_LRA=..:measured_thresh=..:offset=..:linear=true -ar 48000 master.wav
```

## Captions

Burn an ASS file (exact pixel sizes because PlayResX/Y equal the video size):

```
ffmpeg -i picture.mp4 -vf "ass=captions.ass" -c:v libx264 -crf 18 out.mp4
```

Soft track in MP4:

```
ffmpeg -i video.mp4 -i captions.srt -map 0 -map 1 -c copy -c:s mov_text -metadata:s:s:0 language=eng out.mp4
```

SRT burned with the plain `subtitles` filter uses a 384x288 script resolution, so `force_style` font sizes are not pixels. Prefer ASS.

## Platform targets (check current platform documentation before delivery)

| Target | Container | Video | Audio | Notes |
|---|---|---|---|---|
| YouTube long form | MP4 | H.264 High, 1920x1080, 30 fps, CRF 18 | AAC 48 kHz 192 kb/s+ | upload SRT separately |
| YouTube Shorts | MP4 | 1080x1920, up to the platform's current length limit | same | keep captions above y=1700 |
| Social vertical | MP4 | 1080x1920 | same | burned captions recommended (many viewers watch muted) |

## Hold the last frame

```
ffmpeg -i in.mp4 -vf "tpad=stop_mode=clone:stop_duration=1.2" -c:v libx264 -crf 16 out.mp4
```
