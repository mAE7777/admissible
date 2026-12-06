export const MAX_DOCUMENT_CODEPOINTS = 12_000;

export function documentCodePointLength(value: string): number {
  return Array.from(value.replace(/\r\n?/g, "\n").normalize("NFC")).length;
}
