/**
 * CSV files people import (contacts, products, sales), read the way spreadsheets save them.
 *
 * Excel on Windows saves "CSV" in Windows-1252, "Unicode Text" in UTF-16, and in many
 * European locales separates columns with semicolons. Each is read as what it is, so names
 * are never garbled and a file with an email column is never told it has none.
 */

/** The largest file an import takes: the API's limit (2,000,000 bytes). */
export const CSV_MAX_BYTES = 2_000_000;

/** 5_600_000 → "5.6 MB". */
export const megabytes = (bytes: number): string => `${(Math.ceil(bytes / 100_000) / 10).toLocaleString("en-IN")} MB`;

/** What to say about a file too big to import; null when it fits. */
export function csvTooBig(size: number): string | null {
  if (size <= CSV_MAX_BYTES) return null;
  return `This file is ${megabytes(size)}; a file can be up to ${megabytes(CSV_MAX_BYTES)}. Split it into smaller files and import each one.`;
}

export interface DecodedCsv {
  text: string;
  /** Something the person should know about how the file was read. */
  note?: string;
}

/** The file's text: UTF-8, UTF-16 (with its byte order mark) or, failing UTF-8, Windows-1252. */
export function decodeCsv(bytes: Uint8Array): DecodedCsv {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return { text: new TextDecoder("utf-16le").decode(bytes.subarray(2)) };
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return { text: new TextDecoder("utf-16be").decode(bytes.subarray(2)) };
  // A UTF-8 byte order mark is dropped by the decoder itself.
  try {
    return { text: new TextDecoder("utf-8", { fatal: true }).decode(bytes) };
  } catch {
    return {
      text: new TextDecoder("windows-1252").decode(bytes),
      note: "The file was not saved as UTF-8, so it was read as a Windows spreadsheet file. Check that names with accents look right.",
    };
  }
}

/** The separator of the header line, outside quotes: a comma unless there is none and a semicolon or a tab is used. */
export function separatorOf(text: string): "," | ";" | "\t" {
  const counts = { ",": 0, ";": 0, "\t": 0 };
  let quoted = false;
  for (const ch of text) {
    if (ch === '"') quoted = !quoted;
    else if (!quoted && (ch === "\n" || ch === "\r")) break;
    else if (!quoted && (ch === "," || ch === ";" || ch === "\t")) counts[ch] += 1;
  }
  if (counts[","] > 0) return ",";
  if (counts[";"] >= counts["\t"] && counts[";"] > 0) return ";";
  return counts["\t"] > 0 ? "\t" : ",";
}

/** Rows of a CSV with this separator; quotes as RFC 4180 ("" is a quote inside a quoted field). */
function rowsOf(text: string, sep: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]!;
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        field += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === sep) {
      row.push(field);
      field = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else field += ch;
  }
  if (field !== "" || row.length) {
    row.push(field);
    rows.push(row);
  }
  return rows;
}

const commaField = (v: string) => (/[",\r\n]/.test(v) ? `"${v.replaceAll('"', '""')}"` : v);

/** The file as comma-separated text, which is what the API reads. */
export function asCommaCsv(text: string): string {
  const sep = separatorOf(text);
  if (sep === ",") return text;
  return rowsOf(text, sep)
    .map((r) => r.map(commaField).join(","))
    .join("\n");
}

/** A CSV file from a form, ready for the API, or why it cannot be imported. */
export async function readCsvFile(file: File): Promise<DecodedCsv | { error: string }> {
  const big = csvTooBig(file.size);
  if (big) return { error: big };
  const decoded = decodeCsv(new Uint8Array(await file.arrayBuffer()));
  return { ...decoded, text: asCommaCsv(decoded.text) };
}
