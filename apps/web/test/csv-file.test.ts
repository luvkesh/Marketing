import { describe, expect, it } from "vitest";

import { asCommaCsv, CSV_MAX_BYTES, csvTooBig, decodeCsv, readCsvFile, separatorOf } from "@/lib/csv-file";

const latin1 = (text: string) => Uint8Array.from(Array.from(text, (c) => c.charCodeAt(0)));
function utf16le(text: string): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(new ArrayBuffer(2 + text.length * 2));
  out.set([0xff, 0xfe]);
  for (let i = 0; i < text.length; i++) {
    out[2 + i * 2] = text.charCodeAt(i) & 0xff;
    out[3 + i * 2] = text.charCodeAt(i) >> 8;
  }
  return out;
}

describe("CSV files as spreadsheets save them", () => {
  it("reads UTF-8, with or without its byte order mark", () => {
    const bytes = new TextEncoder().encode("email,name\nj@x.test,José\n");
    expect(decodeCsv(bytes)).toEqual({ text: "email,name\nj@x.test,José\n" });
    expect(decodeCsv(Uint8Array.from([0xef, 0xbb, 0xbf, ...bytes])).text).toBe("email,name\nj@x.test,José\n");
  });

  it("reads a Windows (Latin-1) file without garbling names, and says how it read it", () => {
    const read = decodeCsv(latin1("email,name\njose@t5enc.test,José Núñez\n"));
    expect(read.text).toBe("email,name\njose@t5enc.test,José Núñez\n");
    expect(read.note).toMatch(/not saved as UTF-8/);
  });

  it("reads Excel's Unicode Text (UTF-16) with its tabs", async () => {
    const read = await readCsvFile(new File([utf16le("email\tname\njose@x.test\tJosé\n")], "u.txt"));
    expect("error" in read ? read.error : read.text).toBe("email,name\njose@x.test,José");
  });

  it("reads semicolon files, keeping quoted commas and semicolons", () => {
    expect(separatorOf("email;name;phone\n")).toBe(";");
    expect(separatorOf('"a;b",c\n')).toBe(",");
    expect(asCommaCsv('email;name;note\r\nj@x.test;"Doe, Jane";"a ""b""; c"\r\n')).toBe(
      'email,name,note\nj@x.test,"Doe, Jane","a ""b""; c"',
    );
    const plain = "email,name\nj@x.test,Jane\n";
    expect(asCommaCsv(plain)).toBe(plain);
  });

  it("says a file is too big before it is sent, with its size and the limit", async () => {
    expect(csvTooBig(CSV_MAX_BYTES)).toBeNull();
    expect(csvTooBig(5_600_000)).toBe("This file is 5.6 MB; a file can be up to 2 MB. Split it into smaller files and import each one.");
    const big = await readCsvFile(new File(["x".repeat(CSV_MAX_BYTES + 1)], "big.csv"));
    expect("error" in big).toBe(true);
  });
});
