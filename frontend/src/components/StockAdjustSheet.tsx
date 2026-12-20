import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

export type StockReason = "uso" | "reposicion" | "ajuste";

interface StockAdjustSheetProps {
  name: string;
  quantity: number;
  unit: string;
  onClose: () => void;
  /** Applies the change; the sheet closes when it resolves. */
  onConfirm: (delta: number, reason: StockReason) => Promise<void>;
}

type Mode = "uso" | "reposicion" | "total";

const MODES: Array<{ mode: Mode; label: string }> = [
  { mode: "uso", label: "Usé" },
  { mode: "reposicion", label: "Repuse" },
  { mode: "total", label: "Conté" },
];

// Shortcuts that make sense for the unit: grams and millilitres move in larger steps.
function presetsFor(unit: string): number[] {
  const u = unit.toLowerCase();
  if (u === "g" || u === "ml") return [50, 100, 250, 500];
  if (u === "kg" || u === "l" || u === "m") return [0.25, 0.5, 1, 2];
  return [1, 2, 5, 10];
}

const fmt = (n: number) => String(Math.round(n * 1000) / 1000).replace(".", ",");

/**
 * Bottom sheet to record usage, a restock or a recount in any amount, instead
 * of tapping -1/+1. Rendered in a portal so it is not clipped by list rows.
 */
export function StockAdjustSheet({ name, quantity, unit, onClose, onConfirm }: StockAdjustSheetProps) {
  const [mode, setMode] = useState<Mode>("uso");
  const [amount, setAmount] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const value = Number(amount.replace(",", "."));
  const valid = amount.trim() !== "" && Number.isFinite(value) && value >= 0 && (mode === "total" || value > 0);
  const delta = !valid ? 0 : mode === "uso" ? -value : mode === "reposicion" ? value : value - quantity;
  const result = Math.max(0, quantity + delta);

  const confirm = async () => {
    if (!valid || delta === 0 || saving) return;
    setSaving(true);
    setError(null);
    try {
      await onConfirm(delta, mode === "total" ? "ajuste" : mode);
      onClose();
    } catch {
      setError("No se pudo guardar el cambio");
      setSaving(false);
    }
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center" role="dialog" aria-modal="true" aria-label={`Ajustar stock de ${name}`}>
      <button type="button" aria-label="Cerrar" className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative w-full sm:max-w-sm bg-white dark:bg-[#1C2024] rounded-t-2xl sm:rounded-2xl p-4 pb-[max(1rem,env(safe-area-inset-bottom))] space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="font-bold text-sm truncate">{name}</div>
            <div className="text-xs text-slate-500">
              Hay {fmt(quantity)} {unit}
            </div>
          </div>
          <button type="button" onClick={onClose} aria-label="Cerrar" className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-slate-100 dark:bg-slate-800" role="radiogroup">
          {MODES.map((m) => (
            <button
              key={m.mode}
              type="button"
              role="radio"
              aria-checked={mode === m.mode}
              onClick={() => setMode(m.mode)}
              className={`py-1.5 rounded-lg text-xs font-semibold ${
                mode === m.mode ? "bg-white dark:bg-[#1C2024] shadow-xs" : "text-slate-500"
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <input
            ref={inputRef}
            type="text"
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void confirm()}
            placeholder={mode === "total" ? "Cantidad que hay ahora" : "Cantidad"}
            aria-label="Cantidad"
            className="flex-1 min-w-0 px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-base"
          />
          <span className="text-sm text-slate-500 shrink-0">{unit}</span>
        </div>

        {mode !== "total" && (
          <div className="flex gap-1.5">
            {presetsFor(unit).map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setAmount(fmt(p))}
                className="flex-1 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold"
              >
                {fmt(p)}
              </button>
            ))}
          </div>
        )}

        {error && <div className="text-xs text-red-600">{error}</div>}

        <button
          type="button"
          onClick={() => void confirm()}
          disabled={!valid || delta === 0 || saving}
          className="w-full py-2.5 rounded-xl bg-[#D97706] text-white text-sm font-semibold disabled:opacity-50"
        >
          {valid && delta !== 0 ? `Guardar · quedarán ${fmt(result)} ${unit}` : "Guardar"}
        </button>
      </div>
    </div>,
    document.body
  );
}
