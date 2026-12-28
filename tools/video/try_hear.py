"""Temporary: what the Hindi listener hears on this machine, as it is and with unsigned weights."""

import collections
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import onnx
import soundfile as sf
from onnx import numpy_helper as nh

from mosvideo import hear

print(re.findall(r"Model name.*", subprocess.run(["lscpu"], capture_output=True, text=True).stdout))
print(sorted(set(re.findall(r"avx\w*|fma", Path("/proc/cpuinfo").read_text()))))
flat = Path(".cache/models/whisper-turbo-u8")
flat.mkdir(exist_ok=True)
for part in ("encoder", "decoder"):
    m = onnx.load(str(hear.ASR_HI / f"turbo-{part}.int8.onnx"))
    init = {t.name: t for t in m.graph.initializer}
    done = set()
    for n in m.graph.node:
        if n.op_type == "MatMulInteger":
            for i in (n.input[1], n.input[3]):
                if i not in done:
                    init[i].CopyFrom(nh.from_array((nh.to_array(init[i]).astype(np.int16) + 128).astype(np.uint8), i))
                    done.add(i)
    onnx.save(m, str(flat / f"turbo-{part}.int8.onnx"))
(flat / "turbo-tokens.txt").write_bytes((hear.ASR_HI / "turbo-tokens.txt").read_bytes())
f = next(Path(".cache/spoken").rglob("1458f8ca94142c08df47.*"))
f = next(p for p in f.parent.glob("1458f8ca94142c08df47.*") if p.suffix != ".json")
x, rate = sf.read(f, dtype="float32")
print(f, rate, len(x) / rate)
CUTS = [(0.0, 3.0), (4.42, 9.1), (10.13, 16.5), (17.18, 24.4), (24.87, 28.96), (29.54, 36.76), (37.4, 41.65), (44.16, 52.03)]
first = hear.ASR_HI
for name, where in (("as it is", first), ("unsigned", flat)):
    hear.ASR_HI = where
    hear._recs.clear()
    for a, b in CUTS:
        t = time.time()
        print(name, a, round(time.time() - t), hear.transcribe(np.asarray(x[int(a * rate) : int(b * rate)]), rate, "hi")[:160], round(time.time() - t), "s", flush=True)
