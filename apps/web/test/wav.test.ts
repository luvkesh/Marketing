import { describe, expect, it } from "vitest";

import { encodeWav, lengthWords, WAV_RATE } from "@/lib/wav";

describe("a browser recording as a WAV file", () => {
  it("writes a 16-bit mono header the API's checks read", () => {
    const wav = encodeWav(new Float32Array([0, 1, -1, 0.5]));
    const view = new DataView(wav.buffer);
    const text = (at: number) => String.fromCharCode(...wav.slice(at, at + 4));
    expect([text(0), text(8), text(12), text(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint32(24, true)).toBe(WAV_RATE);
    expect(view.getUint16(34, true)).toBe(16);
    expect(view.getUint32(40, true)).toBe(8);
    expect([view.getInt16(44, true), view.getInt16(46, true), view.getInt16(48, true)]).toEqual([0, 32767, -32768]);
    expect(wav.length).toBe(52);
  });

  it("clips loud samples instead of wrapping them", () => {
    const view = new DataView(encodeWav(new Float32Array([3, -3])).buffer);
    expect([view.getInt16(44, true), view.getInt16(46, true)]).toEqual([32767, -32768]);
  });

  it("says a length in minutes and seconds", () => {
    expect([lengthWords(9.7), lengthWords(65), lengthWords(120)]).toEqual(["9 s", "1 min 05 s", "2 min 00 s"]);
  });
});
