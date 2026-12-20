# In-app voice guide recordings

One file per page guide in `lib/voice-guide.ts` (`VOICE_GUIDE`, plus `fallback.mp3` for `FALLBACK_GUIDE`), named by the page's first path segment. `words.json` holds the words each file was recorded from; `test/voice-guide.test.ts` fails if they differ, so changing a guide means recording it again.

Voice: the site's shared voice, Kokoro v1.0 "site" (`af_heart`'s sound with a livelier melody) at speed 1.05, misaki pronunciation. Kokoro-82M is Apache-2.0 (commercial use allowed); kokoro-onnx is MIT. Recipe and model links: `/mnt/project-files/voice/README.md` in the project files (`say.py`). Same licence notes as `public/landing/tour/README.md`.

To record: `speak(text)` from `say.py` per guide ("enquiries" is said as "inquiries", which misaki knows), then
`ffmpeg -i <key>.wav -af "highpass=f=75,loudnorm=I=-17:TP=-1.5:LRA=11,aresample=24000" -ac 1 -c:a libmp3lame -b:a 56k <key>.mp3`, update `words.json`, and check the words with speech recognition.
