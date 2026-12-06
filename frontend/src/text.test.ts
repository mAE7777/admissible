import { describe, expect, it } from "vitest";
import { documentCodePointLength, MAX_DOCUMENT_CODEPOINTS } from "./text";

describe("Unicode code-point document limit", () => {
  it("counts astral characters as one code point", () => {
    expect(documentCodePointLength("A😀B")).toBe(3);
  });

  it("counts NFC and LF text without capping the count", () => {
    const atLimit = "😀".repeat(MAX_DOCUMENT_CODEPOINTS);
    expect(documentCodePointLength(atLimit)).toBe(MAX_DOCUMENT_CODEPOINTS);
    expect(documentCodePointLength(`${atLimit}e\u0301\r\n\r`)).toBe(MAX_DOCUMENT_CODEPOINTS + 3);
  });
});
