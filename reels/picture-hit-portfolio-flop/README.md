# Picture Hit, Portfolio Flop

A 9:16 Instagram Reel in Remotion: India's record 2026 box office against the
Nifty 50's first negative year since 2015.

## Render

```bash
npm install
npm run render     # writes out/reel.mp4 and out/cover.png
```

## Add the voice-over

1. Save the recording as `voiceover.mp3` in this folder.
2. Run `npm run render` again.

The first run with a voice builds Whisper and downloads its speech model
(1.5 GB) into `whisper/`, so it needs git, cmake, a C++ compiler, and access to
github.com, huggingface.co and its download server us.aws.cdn.hf.co. Everything
runs on your machine; the recording is not uploaded. Each scene and every number
is then re-timed to the spoken words, and the reel takes the length of the
recording.

Behind a proxy, Node does not download the model by itself. Fetch it with curl:

```bash
curl -L -o whisper/ggml-medium.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-medium.bin
```

`npm run sync` prints how much of the script was recognised, the frame each
number lands on, and any words it timed from their neighbours. Below 60% it
stops and changes nothing. The transcript is saved to `src/transcript.json`. If
a word is off, correct its `start` there and render again. Set `WHISPER_MODEL`
(for example `large-v3`) to use a different model; the default is `medium`.

Without `voiceover.mp3`, the fallback timings in `src/data.ts` are used and
there is no voice track.

## Check

```bash
npm run check      # script, captions, numbers against chart data, sync logic
npm run audit      # text position, size and overlaps, measured on rendered frames
npm run stills     # first frame, middle of every scene, last frame
npm run studio     # live preview
```

## Where things are

- `src/data.ts`: every number, the voice-over script and the caption groups
- `src/scenes/`: one file per scene (`WhyTwist.tsx` covers scenes 5 and 6)
- `src/sfx.ts`: when each sound plays, and how loud
- `scripts/make-assets.ts`: synthesises the sounds and film grain, copies fonts

## Sources

Fonts: Anton and Mukta from Google Fonts, SIL Open Font License. India outline:
Natural Earth, India point-of-view boundaries, public domain.
