export function extractLocationShortCode(raw: string): string | null {
  const trimmed = raw.trim();
  const match = trimmed.match(/\/l\/([a-zA-Z0-9_-]+)/);
  if (match) return match[1];
  if (/^[a-zA-Z0-9_-]{6,16}$/.test(trimmed)) return trimmed;
  return null;
}

export function isWebNfcSupported(): boolean {
  return typeof window !== "undefined" && "NDEFReader" in window;
}

export async function writeLocationNfcTag(shortCode: string): Promise<void> {
  if (!isWebNfcSupported()) {
    throw new Error(
      "Web NFC solo está disponible en Chrome para Android sobre HTTPS."
    );
  }
  const NDEFReaderCtor = (window as unknown as { NDEFReader: new () => any })
    .NDEFReader;
  const ndef = new NDEFReaderCtor();
  const url = `${window.location.origin}/l/${shortCode}`;
  await ndef.write({
    records: [{ recordType: "url", data: url }],
  });
}

export async function scanLocationNfcTag(
  onCode: (shortCode: string, serialNumber?: string) => void,
  signal?: AbortSignal
): Promise<void> {
  if (!isWebNfcSupported()) {
    throw new Error(
      "Web NFC solo está disponible en Chrome para Android sobre HTTPS."
    );
  }
  const NDEFReaderCtor = (window as unknown as { NDEFReader: new () => any })
    .NDEFReader;
  const ndef = new NDEFReaderCtor();
  await ndef.scan({ signal });

  ndef.onreading = (event: {
    serialNumber?: string;
    message?: { records?: Array<{ recordType: string; data: DataView }> };
  }) => {
    const records = event.message?.records || [];
    const decoder = new TextDecoder();
    for (const rec of records) {
      if (rec.recordType === "url" || rec.recordType === "text") {
        const text = decoder.decode(rec.data);
        const match = text.match(/\/l\/([a-zA-Z0-9_-]+)/);
        if (match) {
          onCode(match[1], event.serialNumber);
          return;
        }
      }
    }
  };
}
