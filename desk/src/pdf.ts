// The text of a PDF ticket. The browser reads it, so the file does not leave the device (ADR-035).
import { ApiError } from "./api";

const MOST_BYTES = 10_000_000;
const MOST_PAGES = 5; // after them come the rules of the airline
const MOST_LETTERS = 20_000; // what the server takes
const MOST_MS = 20_000;

interface Piece {
  str: string;
  width: number;
  height: number;
  transform: number[]; // [4]: from the left, [5]: from the bottom
}

const left = (p: Piece) => p.transform[4]!;
const height = (p: Piece) => p.transform[5]!;

/** A row with each word once. IndiGo makes a bold word from four copies on the same place, and each copy is cut into
 * other pieces. So the widest pieces stay, and what lies on them goes. */
function once(row: Piece[]): Piece[] {
  const kept: Piece[] = [];
  for (const p of row.slice(0, 2000).sort((a, b) => b.width - a.width)) {
    const copy = kept.some(
      (k) =>
        Math.abs(height(k) - height(p)) < p.height * 0.1 &&
        Math.min(left(k) + k.width, left(p) + p.width) - Math.max(left(k), left(p)) >
          Math.min(p.height * 0.15, p.width / 2),
    );
    if (!copy) kept.push(p);
  }
  return kept.sort((a, b) => left(a) - left(b));
}

/** The text in rows, as the eye sees them. A file can have a table by its columns. */
export function lines(items: (Piece | object)[]): string {
  const pieces = items.filter((i): i is Piece => "str" in i && String(i.str).trim() !== "");
  pieces.sort((a, b) => height(b) - height(a));
  const rows: Piece[][] = [];
  for (const piece of pieces) {
    const first = rows.at(-1)?.[0];
    if (first && height(first) - height(piece) < first.height / 2) rows.at(-1)!.push(piece);
    else rows.push([piece]);
  }
  const words = (row: Piece[]) => {
    let end = Infinity;
    let line = "";
    for (const p of once(row)) {
      line += (left(p) - end > p.height * 0.15 ? " " : "") + p.str;
      end = left(p) + p.width;
    }
    return line;
  };
  return rows.map(words).join("\n");
}

const refuse = (why: string) => new ApiError(0, "file", why);

export async function pdfText(file: File): Promise<string> {
  if (file.size > MOST_BYTES) throw refuse("This file is too large. A ticket has less than 10 MB.");
  // Only now: it is five times as large as the page. "legacy" is for the browser of an older phone.
  const [pdf, { default: PdfWorker }, data] = await Promise.all([
    import("pdfjs-dist/legacy/build/pdf.mjs"),
    import("pdfjs-dist/legacy/build/pdf.worker.min.mjs?worker"),
    file.arrayBuffer(),
  ]).catch(() => {
    throw refuse("I could not open the PDF reader. Load this page again."); // no network, or a new version is live
  });
  const port = new PdfWorker(); // a new one for each file: a bad file cannot stop the next one
  let timer = 0;
  const late = new Promise<never>((_, reject) => {
    timer = window.setTimeout(() => reject(refuse("This PDF takes too long. Paste its text below.")), MOST_MS);
  });
  try {
    const worker = pdf.PDFWorker.create({ port, verbosity: pdf.VerbosityLevel.ERRORS });
    const read = async () => {
      const doc = await pdf.getDocument({ data, worker, verbosity: pdf.VerbosityLevel.ERRORS }).promise;
      const pages: string[] = [];
      for (let n = 1; n <= Math.min(doc.numPages, MOST_PAGES); n++)
        pages.push(lines((await (await doc.getPage(n)).getTextContent()).items));
      return pages.join("\n").trim().slice(0, MOST_LETTERS);
    };
    const text = await Promise.race([read(), late]);
    if (!text) throw refuse("This PDF is a picture with no text. Fill in the fields yourself.");
    return text;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (e instanceof pdf.PasswordException)
      throw refuse("This PDF has a password. Open it, copy its text and paste it below.");
    throw refuse("I cannot open this file. I read PDF tickets only.");
  } finally {
    clearTimeout(timer);
    port.terminate();
  }
}
