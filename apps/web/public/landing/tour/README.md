# Homepage audio tour recordings

One file per part of the "Listen to the tour" player (`TOUR` in `apps/web/lib/site.ts`). `words.json` holds the words each file was recorded from; `test/site.test.ts` fails if they differ from the words shown, so changing a part's words means recording it again.

## Voice and licence

- Voice: Kokoro v1.0 "site" voice at speed 1.05: `af_heart`'s sound (American English, female) with a livelier melody taken toward `af_sarah` (owner 2026-12-19: "add more expressions and excitement to it. It's marketing!"). The same voice is used for the product tour video.
- Model: Kokoro-82M by hexgrad, Apache License 2.0 (weights and voice packs), which allows commercial use. Run with the `kokoro-onnx` package (MIT) and `misaki` (Apache-2.0) for pronunciation, and the `kokoro-v1.0.onnx` / `voices-v1.0.bin` files from the `model-files-v1.0` release of https://github.com/thewh1teagle/kokoro-onnx (checked 2026-12-19: "kokoro-onnx: MIT, kokoro model: Apache 2.0").
- No outside service was used; the recordings were made on a build machine.

## How to record again

The shared recipe (install steps, model links, writing tips) is `/mnt/project-files/voice/README.md` in the project files, with `say.py`.

1. For each part, `say.py site 1.05 <n>.wav "<words>"`: misaki turns the words into sounds (`en.G2P(trf=False, british=False)`), Kokoro speaks them at speed 1.0, silence is trimmed at both ends.
2. `ffmpeg -i <n>.wav -af "highpass=f=75,loudnorm=I=-17:TP=-1.5:LRA=11,aresample=24000" -ac 1 -c:a libmp3lame -b:a 64k <name>.mp3`
3. Update `words.json`, and check the words by speech recognition (a Whisper model), since a build machine cannot listen.
