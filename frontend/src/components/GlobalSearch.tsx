import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { Clock, FolderTree, Package, Search, X } from "lucide-react";
import { Item, LocationNode } from "../types";
import { apiFetch } from "../utils/api";

interface SearchResponse {
  items: Item[];
  locations: LocationNode[];
}

type Result =
  | { kind: "item"; item: Item }
  | { kind: "location"; location: LocationNode }
  | { kind: "all"; query: string };

const RECENT_KEY = "hi_recent_searches";
const MAX_RECENT = 6;

function loadRecent(): string[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter((v) => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function saveRecent(query: string) {
  const next = [query, ...loadRecent().filter((q) => q !== query)].slice(0, MAX_RECENT);
  localStorage.setItem(RECENT_KEY, JSON.stringify(next));
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)
  );
}

export function GlobalSearch() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [data, setData] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const [recent, setRecent] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const close = useCallback(() => {
    setOpen(false);
    setQ("");
    setData(null);
    setActive(0);
  }, []);

  const openSearch = useCallback(() => {
    setRecent(loadRecent());
    setOpen(true);
  }, []);

  // Ctrl/Cmd+K anywhere, "/" when not typing in a field.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openSearch();
      } else if (e.key === "/" && !isTypingTarget(e.target)) {
        e.preventDefault();
        openSearch();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openSearch]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    const term = q.trim();
    if (!term) {
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const timer = setTimeout(async () => {
      try {
        const res = await apiFetch<SearchResponse>(
          `/api/search?${new URLSearchParams({ q: term, limit: "8" })}`
        );
        if (!cancelled) {
          setData(res);
          setActive(0);
        }
      } catch {
        if (!cancelled) setData({ items: [], locations: [] });
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 150);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [q]);

  const results: Result[] = data
    ? [
        ...data.items.map((item) => ({ kind: "item" as const, item })),
        ...data.locations.map((location) => ({ kind: "location" as const, location })),
        ...(data.items.length > 0 ? [{ kind: "all" as const, query: q.trim() }] : []),
      ]
    : [];

  const choose = (result: Result) => {
    saveRecent(q.trim());
    close();
    if (result.kind === "item") navigate(`/items/${result.item.id}`);
    else if (result.kind === "location") navigate(`/locations/${result.location.id}`);
    else navigate(`/?${new URLSearchParams({ q: result.query })}`);
  };

  const onInputKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") close();
    else if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === "Enter" && results[active]) {
      e.preventDefault();
      choose(results[active]);
    }
  };

  const rowClass = (idx: number) =>
    `w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left ${
      idx === active ? "bg-[#D97706]/15" : "hover:bg-slate-100 dark:hover:bg-slate-800"
    }`;

  let index = -1;

  return (
    <>
      <button
        type="button"
        onClick={openSearch}
        aria-label="Buscar"
        className="flex items-center gap-2 h-9 px-2.5 md:px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 text-sm"
      >
        <Search className="w-4 h-4" />
        <span className="hidden xl:inline">Buscar</span>
        <kbd className="hidden xl:inline whitespace-nowrap text-[10px] font-mono px-1.5 py-0.5 rounded border border-slate-300 dark:border-slate-600">
          Ctrl K
        </kbd>
      </button>

      {/* Portal: the header's backdrop-filter would make position:fixed relative to it. */}
      {open && createPortal(
        <div
          className="fixed inset-0 z-50 bg-black/40 flex justify-center md:pt-[10vh]"
          onMouseDown={(e) => e.target === e.currentTarget && close()}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Buscar en el inventario"
            className="w-full h-full md:h-auto md:self-start md:max-h-[70vh] md:max-w-xl bg-white dark:bg-[#1C2024] md:rounded-2xl shadow-xl flex flex-col overflow-hidden"
          >
            <div className="flex items-center gap-2 px-4 h-14 border-b border-slate-200 dark:border-slate-800 shrink-0">
              <Search className="w-4 h-4 text-slate-400 shrink-0" />
              <input
                ref={inputRef}
                type="text"
                role="searchbox"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={onInputKey}
                placeholder="Ítem, marca, modelo, código o ubicación"
                aria-label="Texto a buscar"
                className="flex-1 bg-transparent text-base focus:outline-none"
                autoComplete="off"
                enterKeyHint="search"
              />
              <button
                type="button"
                onClick={close}
                aria-label="Cerrar búsqueda"
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="overflow-y-auto p-2" aria-live="polite">
              {!q.trim() && recent.length > 0 && (
                <div>
                  <div className="px-3 py-1.5 text-[11px] font-semibold uppercase text-slate-500">
                    Recientes
                  </div>
                  {recent.map((term) => (
                    <button
                      key={term}
                      type="button"
                      onClick={() => setQ(term)}
                      className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-left text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
                    >
                      <Clock className="w-4 h-4 text-slate-400" />
                      {term}
                    </button>
                  ))}
                </div>
              )}

              {q.trim() && data && results.length === 0 && !loading && (
                <p className="px-3 py-6 text-sm text-center text-slate-500">
                  Sin resultados para «{q.trim()}».
                </p>
              )}

              {data && data.items.length > 0 && (
                <div>
                  <div className="px-3 py-1.5 text-[11px] font-semibold uppercase text-slate-500">
                    Ítems
                  </div>
                  {data.items.map((item) => {
                    index += 1;
                    const idx = index;
                    return (
                      <button
                        key={`i${item.id}`}
                        type="button"
                        onClick={() => choose({ kind: "item", item })}
                        onMouseEnter={() => setActive(idx)}
                        className={rowClass(idx)}
                      >
                        {item.photo_path ? (
                          <img
                            src={`/api/media/photos/${item.photo_path}`}
                            alt=""
                            className="w-10 h-10 rounded-lg object-cover shrink-0"
                          />
                        ) : (
                          <div className="w-10 h-10 rounded-lg bg-slate-100 dark:bg-slate-800 flex items-center justify-center shrink-0">
                            <Package className="w-5 h-5 text-slate-400" />
                          </div>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium truncate">{item.name}</div>
                          <div className="text-xs text-slate-500 truncate">
                            {[item.brand, item.model].filter(Boolean).join(" · ") ||
                              "Sin marca"}
                            {item.location_path ? ` — ${item.location_path}` : ""}
                          </div>
                        </div>
                        <span
                          className={`text-xs font-semibold shrink-0 ${
                            item.is_low_stock ? "text-[#D97706]" : "text-slate-500"
                          }`}
                        >
                          {item.quantity} {item.unit}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}

              {data && data.locations.length > 0 && (
                <div>
                  <div className="px-3 py-1.5 text-[11px] font-semibold uppercase text-slate-500">
                    Ubicaciones
                  </div>
                  {data.locations.map((location) => {
                    index += 1;
                    const idx = index;
                    return (
                      <button
                        key={`l${location.id}`}
                        type="button"
                        onClick={() => choose({ kind: "location", location })}
                        onMouseEnter={() => setActive(idx)}
                        className={rowClass(idx)}
                      >
                        <div className="w-10 h-10 rounded-lg bg-[#2563EB]/10 flex items-center justify-center shrink-0">
                          <FolderTree className="w-5 h-5 text-[#2563EB]" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium truncate">{location.name}</div>
                          <div className="text-xs text-slate-500 truncate">
                            {location.full_path}
                          </div>
                        </div>
                        <span className="text-xs text-slate-500 shrink-0">
                          {location.total_item_count} ítems
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}

              {data && data.items.length > 0 && (() => {
                index += 1;
                const idx = index;
                return (
                  <button
                    type="button"
                    onClick={() => choose({ kind: "all", query: q.trim() })}
                    onMouseEnter={() => setActive(idx)}
                    className={`${rowClass(idx)} text-sm text-[#D97706] font-medium justify-center`}
                  >
                    Ver todos en Inventario
                  </button>
                );
              })()}
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
}
