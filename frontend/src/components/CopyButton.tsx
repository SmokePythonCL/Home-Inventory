import { useState } from "react";

/** Copies text and says so for a moment. */
export function CopyButton({
  text,
  label,
  className = "text-[#2563EB] underline",
}: {
  text: string;
  label: string;
  className?: string;
}) {
  const [result, setResult] = useState<string | null>(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setResult("Copiado");
    } catch {
      // The clipboard needs HTTPS or localhost; on the LAN the text has to be selected by hand.
      setResult("Selecciónalo a mano");
    }
    setTimeout(() => setResult(null), 2000);
  };
  return (
    <button type="button" onClick={copy} className={className} aria-live="polite">
      {result ?? label}
    </button>
  );
}
