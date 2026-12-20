import { FormEvent, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link2, Search, X } from "lucide-react";
import { apiFetch, ApiError } from "../utils/api";

export interface PhotoCandidate {
  url: string;
  source: string;
  thumbnail: string;
}

interface PhotoPickerProps {
  initialQuery: string;
  barcode?: string;
  /** Shows "keep my photo" when the item already has one. */
  hasCurrentPhoto?: boolean;
  onClose: () => void;
  /** thumbnail is null for a pasted URL. The picker closes when it resolves. */
  onPick: (url: string, thumbnail: string | null, keepCurrent: boolean) => Promise<void>;
}

const SOURCE_LABEL: Record<string, string> = {
  openfoodfacts: "Open Food Facts",
  openproductsfacts: "Open Products Facts",
  web: "Web",
  tienda: "Tienda",
};

/** Finds a nicer picture for an item: web search (barcode databases + Gemini) or a pasted URL. */
export function PhotoPicker({ initialQuery, barcode, hasCurrentPhoto, onClose, onPick }: PhotoPickerProps) {
  const [query, setQuery] = useState(initialQuery);
  const [url, setUrl] = useState("");
  const [candidates, setCandidates] = useState<PhotoCandidate[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [keepCurrent, setKeepCurrent] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const searchedOnce = useRef(false);

  const search = async (e?: FormEvent) => {
    e?.preventDefault();
    // React bubbles portal events through the component tree: without this, searching
    // from the add-item page would also submit (and create) the item.
    e?.stopPropagation();
    if (!query.trim() && !barcode) return;
    setSearching(true);
    setError(null);
    try {
      const params = new URLSearchParams({ q: query.trim() });
      if (barcode) params.set("barcode", barcode);
      const res = await apiFetch<{ candidates: PhotoCandidate[] }>(`/api/images/search?${params}`);
      setCandidates(res.candidates);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo buscar");
    } finally {
      setSearching(false);
    }
  };

  useEffect(() => {
    if (searchedOnce.current) return;
    searchedOnce.current = true;
    if (initialQuery.trim() || barcode) void search();
    const onKey = (ev: KeyboardEvent) => ev.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // Runs once on open; later searches come from the form.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const pick = async (pickedUrl: string, thumbnail: string | null) => {
    setSaving(true);
    setError(null);
    try {
      await onPick(pickedUrl, thumbnail, keepCurrent);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo usar esa imagen");
      setSaving(false);
    }
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center" role="dialog" aria-modal="true" aria-label="Buscar foto">
      <button type="button" aria-label="Cerrar" className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative w-full sm:max-w-lg max-h-[90vh] overflow-y-auto bg-white dark:bg-[#1C2024] rounded-t-2xl sm:rounded-2xl p-4 pb-[max(1rem,env(safe-area-inset-bottom))] space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="font-bold text-sm">Foto del producto</h2>
          <button type="button" onClick={onClose} aria-label="Cerrar" className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={search} className="flex gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Nombre, marca y modelo"
            aria-label="Buscar foto"
            className="flex-1 min-w-0 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
          />
          <button
            type="submit"
            disabled={searching}
            className="px-3 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50"
          >
            <Search className="w-4 h-4" />
            {searching ? "Buscando..." : "Buscar"}
          </button>
        </form>

        {searching && !candidates && (
          <p className="text-xs text-slate-500">Buscando en la web, puede tardar unos segundos...</p>
        )}
        {candidates && candidates.length === 0 && !searching && (
          <p className="text-xs text-slate-500">No encontré fotos. Prueba con otra búsqueda o pega una URL.</p>
        )}
        {candidates && candidates.length > 0 && (
          <div className="grid grid-cols-3 gap-2">
            {candidates.map((c) => (
              <button
                key={c.url}
                type="button"
                disabled={saving}
                onClick={() => void pick(c.url, c.thumbnail)}
                className="group relative aspect-square rounded-xl overflow-hidden border border-slate-200 dark:border-slate-700 bg-white hover:border-[#D97706] disabled:opacity-50"
              >
                <img src={c.thumbnail} alt="" className="w-full h-full object-contain" />
                <span className="absolute bottom-0 inset-x-0 text-[10px] bg-black/60 text-white px-1 py-0.5 truncate">
                  {SOURCE_LABEL[c.source] ?? c.source}
                </span>
              </button>
            ))}
          </div>
        )}

        <div className="pt-1 space-y-1.5">
          <label className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
            <Link2 className="w-3.5 h-3.5" />
            O pega la URL de una imagen
          </label>
          <div className="flex gap-2">
            <input
              type="url"
              inputMode="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://..."
              aria-label="URL de la imagen"
              className="flex-1 min-w-0 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
            <button
              type="button"
              disabled={saving || !/^https?:\/\/\S+$/.test(url.trim())}
              onClick={() => void pick(url.trim(), null)}
              className="px-3 py-2 rounded-xl bg-[#D97706] text-white text-xs font-semibold disabled:opacity-50"
            >
              Usar
            </button>
          </div>
        </div>

        {hasCurrentPhoto && (
          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={keepCurrent} onChange={(e) => setKeepCurrent(e.target.checked)} />
            Guardar mi foto actual como adjunto
          </label>
        )}

        {saving && <p className="text-xs text-slate-500">Descargando imagen...</p>}
        {error && <div className="text-xs text-red-600">{error}</div>}
      </div>
    </div>,
    document.body
  );
}
