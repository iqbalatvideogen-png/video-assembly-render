#!/usr/bin/env bash
# make_test_assets.sh - build a throwaway test project for assemble.py using only ffmpeg.
# Creates: 3 scene clips per aspect (testsrc2 patterns), a narration stand-in (tones with pauses),
# a music bed, one sfx, voice/words.json and an edit.json that exercises cuts, crossfades,
# ducking, sfx spotting and captions.
#
#   bash make_test_assets.sh /path/to/testproject
#   python3 assemble.py /path/to/testproject/edit.json
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || -z "${1:-}" ]]; then
  sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
  [[ -z "${1:-}" ]] && exit 1 || exit 0
fi
command -v ffmpeg >/dev/null || { echo "ffmpeg not found" >&2; exit 2; }

P="$1"
mkdir -p "$P/scenes" "$P/voice" "$P/audio" "$P/out"
FF=(ffmpeg -hide_banner -loglevel error -y)

# Scene clips: 3 x 4 s per aspect, different colours/patterns so joins are visible.
i=0
for spec in "testsrc2" "smptehdbars" "rgbtestsrc"; do
  i=$((i + 1))
  "${FF[@]}" -f lavfi -i "${spec}=size=1920x1080:rate=30" -t 4 \
    -vf "drawtext=text='S0${i} 16x9 %{pts\:hms}':x=100:y=100:fontsize=64:fontcolor=white:box=1:boxcolor=black@0.6" \
    -c:v libx264 -pix_fmt yuv420p -crf 23 "$P/scenes/s0${i}-16x9.mp4"
  "${FF[@]}" -f lavfi -i "${spec}=size=1080x1920:rate=30" -t 4 \
    -vf "drawtext=text='S0${i} 9x16':x=80:y=200:fontsize=64:fontcolor=white:box=1:boxcolor=black@0.6" \
    -c:v libx264 -pix_fmt yuv420p -crf 23 "$P/scenes/s0${i}-9x16.mp4"
done
# One 16:9-only clip to exercise automatic aspect fitting (blur fill) in the vertical cut.
"${FF[@]}" -f lavfi -i "mandelbrot=size=1920x1080:rate=30" -t 3 -c:v libx264 -pix_fmt yuv420p -crf 23 "$P/scenes/s04-16x9-only.mp4"

# Narration stand-in: three "phrases" of a voiced-like tone with pauses (48 kHz mono).
"${FF[@]}" -f lavfi -i "aevalsrc='0.4*sin(2*PI*180*t)*(0.6+0.4*sin(2*PI*4*t))*between(mod(t,4.2),0.2,3.4)':s=48000:d=12.6" \
  -ac 1 -ar 48000 "$P/voice/voice.wav"

# Music bed: soft two-note pad, 10 s (assemble.py loops it to length).
"${FF[@]}" -f lavfi -i "aevalsrc='0.25*sin(2*PI*220*t)+0.2*sin(2*PI*277.18*t)+0.15*sin(2*PI*329.63*t)':s=48000:d=10" \
  -af "afade=t=in:d=1,afade=t=out:st=9:d=1" -ac 2 -ar 48000 "$P/audio/music.wav"

# SFX: short pluck.
"${FF[@]}" -f lavfi -i "aevalsrc='0.8*sin(2*PI*880*t)*exp(-12*t)':s=48000:d=0.5" -ac 2 -ar 48000 "$P/audio/pluck.wav"

# Word timings matching the three phrases.
cat > "$P/voice/words.json" <<'JSON'
[
 {"w":"Every","s":0.20,"e":0.48},{"w":"parcel","s":0.50,"e":0.92},{"w":"waits","s":0.95,"e":1.30},
 {"w":"longer","s":1.33,"e":1.70},{"w":"than","s":1.72,"e":1.86},{"w":"it","s":1.88,"e":1.96},
 {"w":"moves.","s":1.98,"e":2.50},{"w":"The","s":2.60,"e":2.72},{"w":"truck","s":2.75,"e":3.05},
 {"w":"is","s":3.08,"e":3.18},{"w":"fast.","s":3.20,"e":3.40},
 {"w":"The","s":4.40,"e":4.55},{"w":"queue","s":4.58,"e":4.90},{"w":"at","s":4.93,"e":5.02},
 {"w":"each","s":5.05,"e":5.30},{"w":"hand-off","s":5.33,"e":5.85},{"w":"is","s":5.88,"e":5.98},
 {"w":"not,","s":6.00,"e":6.40},{"w":"and","s":6.55,"e":6.70},{"w":"queues","s":6.72,"e":7.10},
 {"w":"add","s":7.12,"e":7.35},{"w":"up.","s":7.38,"e":7.60},
 {"w":"So","s":8.60,"e":8.80},{"w":"shorten","s":8.85,"e":9.30},{"w":"the","s":9.33,"e":9.45},
 {"w":"wait,","s":9.48,"e":9.90},{"w":"not","s":10.00,"e":10.20},{"w":"the","s":10.23,"e":10.35},
 {"w":"drive.","s":10.38,"e":11.60}
]
JSON

cat > "$P/edit.json" <<'JSON'
{
  "name": "assembly-test",
  "fps": 30,
  "clips": [
    {"id": "S01", "src": {"16:9": "scenes/s01-16x9.mp4", "9:16": "scenes/s01-9x16.mp4"}, "in": 0, "out": 4},
    {"id": "S02", "src": {"16:9": "scenes/s02-16x9.mp4", "9:16": "scenes/s02-9x16.mp4"}, "in": 0.5, "out": 4,
     "transition": {"type": "fade", "duration": 0.5}},
    {"id": "S03", "src": {"16:9": "scenes/s03-16x9.mp4", "9:16": "scenes/s03-9x16.mp4"}, "in": 0, "out": 3},
    {"id": "S04", "src": "scenes/s04-16x9-only.mp4", "fit": "blur", "in": 0, "out": 3,
     "transition": {"type": "fade", "duration": 0.4}}
  ],
  "narration": {"file": "voice/voice.wav", "offset": 0.3, "gain_db": 0},
  "music": {"file": "audio/music.wav", "gain_db": -16, "duck_db": -9, "loop": true, "fade_out": 1.5},
  "sfx": [{"file": "audio/pluck.wav", "t": 3.5, "gain_db": -8}, {"file": "audio/pluck.wav", "t": 7.0, "gain_db": -8}],
  "captions": {"words": "voice/words.json", "mode": "burn", "offset": 0.3},
  "loudness": {"lufs": -14, "true_peak": -1.5},
  "aspects": ["16:9", "9:16"],
  "out_dir": "out"
}
JSON

echo "test project ready: $P"
echo "next: python3 $(dirname "$0")/assemble.py $P/edit.json"
