import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Nfc,
  Package,
  Plus,
  Printer,
  Trash2,
  Wrench,
} from "lucide-react";
import { Item, LocationNode } from "../types";
import { apiFetch } from "../utils/api";
import { isWebNfcSupported, writeLocationNfcTag } from "../utils/nfc";
import { QRCodeSvg } from "../components/QRCodeSvg";

interface LocationDetail extends LocationNode {
  children: LocationNode[];
  items: Item[];
}

export function LocationDetailPage() {
  const { id, shortCode } = useParams<{ id?: string; shortCode?: string }>();
  const navigate = useNavigate();
  const [loc, setLoc] = useState<LocationDetail | null>(null);
  const [nfcMsg, setNfcMsg] = useState<string | null>(null);
  const [writingNfc, setWritingNfc] = useState(false);

  const load = async () => {
    const endpoint = shortCode
      ? `/api/locations/code/${shortCode}`
      : `/api/locations/${id}`;
    const data = await apiFetch<LocationDetail>(endpoint);
    setLoc(data);
  };

  useEffect(() => {
    load();
  }, [id, shortCode]);

  const handleWriteNfc = async () => {
    if (!loc) return;
    setWritingNfc(true);
    setNfcMsg("Acerca el tag NFC (NTAG213/215/216) a la parte trasera del teléfono...");
    try {
      await writeLocationNfcTag(loc.short_code);
      setNfcMsg("¡Tag NFC grabado correctamente!");
    } catch (err) {
      setNfcMsg(err instanceof Error ? err.message : "Error al grabar NFC");
    } finally {
      setWritingNfc(false);
    }
  };

  const handleDelete = async () => {
    if (!loc) return;
    if (!confirm(`¿Eliminar la ubicación "${loc.name}"?`)) return;
    await apiFetch(`/api/locations/${loc.id}`, { method: "DELETE" });
    navigate("/locations");
  };

  if (!loc) {
    return (
      <div className="py-12 text-center text-sm text-slate-500">
        Cargando ubicación...
      </div>
    );
  }

  const shortUrl = `${window.location.origin}/l/${loc.short_code}`;

  return (
    <div className="space-y-4">
      <div className="no-print flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => navigate("/locations")}
          className="inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-900 dark:hover:text-white"
        >
          <ArrowLeft className="w-4 h-4" />
          Ubicaciones
        </button>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => window.print()}
            className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-medium flex items-center gap-1.5"
          >
            <Printer className="w-4 h-4" />
            Imprimir
          </button>
          <button
            type="button"
            onClick={handleDelete}
            className="p-2 rounded-xl text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30"
            aria-label="Eliminar ubicación"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Location Header + QR + NFC */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 flex flex-col sm:flex-row gap-4 items-start sm:items-center justify-between">
        <div className="space-y-1.5">
          <div className="text-xs font-medium text-[#2563EB]">
            {loc.full_path}
          </div>
          <h1 className="text-xl font-bold">{loc.name}</h1>
          {loc.description && (
            <p className="text-sm text-slate-500">{loc.description}</p>
          )}
          <div className="text-xs text-slate-400">
            Código: <span className="font-mono font-semibold">{loc.short_code}</span>
          </div>

          <div className="no-print pt-2 flex flex-wrap gap-2">
            <Link
              to={`/add?locationId=${loc.id}`}
              className="px-3.5 py-2 rounded-xl bg-[#D97706] text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <Plus className="w-4 h-4" />
              Agregar ítem aquí
            </Link>

            {isWebNfcSupported() && (
              <button
                type="button"
                onClick={handleWriteNfc}
                disabled={writingNfc}
                className="px-3.5 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-60"
              >
                <Nfc className="w-4 h-4" />
                {writingNfc ? "Esperando tag..." : "Grabar tag NFC"}
              </button>
            )}
          </div>

          {nfcMsg && (
            <div className="no-print mt-2 text-xs px-3 py-2 rounded-xl bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300">
              {nfcMsg}
            </div>
          )}
        </div>

        <div className="flex flex-col items-center gap-1 shrink-0">
          <QRCodeSvg value={shortUrl} size={112} />
          <span className="text-[10px] font-mono text-slate-500">
            /l/{loc.short_code}
          </span>
        </div>
      </div>

      {/* Sub-containers */}
      {loc.children.length > 0 && (
        <div className="space-y-2">
          <h2 className="text-sm font-bold text-slate-500 uppercase tracking-wide">
            Sub-ubicaciones ({loc.children.length})
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {loc.children.map((c) => (
              <Link
                key={c.id}
                to={`/locations/${c.id}`}
                className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-xl p-3 flex items-center justify-between hover:border-[#D97706]"
              >
                <span className="font-medium text-sm">{c.name}</span>
                <span className="text-xs px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800">
                  {c.total_item_count} ítems
                </span>
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Items inside */}
      <div className="space-y-2">
        <h2 className="text-sm font-bold text-slate-500 uppercase tracking-wide">
          Ítems en esta ubicación ({loc.items.length})
        </h2>
        {loc.items.length === 0 ? (
          <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-6 text-center text-sm text-slate-500">
            No hay ítems directamente en esta ubicación.
          </div>
        ) : (
          <div className="space-y-2">
            {loc.items.map((item) => (
              <Link
                key={item.id}
                to={`/items/${item.id}`}
                className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-xl p-3 flex items-center gap-3 hover:border-[#D97706]"
              >
                <div className="w-12 h-12 rounded-lg bg-slate-100 dark:bg-slate-800 overflow-hidden shrink-0 flex items-center justify-center">
                  {item.photo_path ? (
                    <img
                      src={`/api/media/photos/${item.photo_path}`}
                      alt={item.name}
                      className="w-full h-full object-cover"
                    />
                  ) : item.item_type === "asset" ? (
                    <Wrench className="w-5 h-5 text-slate-400" />
                  ) : (
                    <Package className="w-5 h-5 text-slate-400" />
                  )}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="font-semibold text-sm truncate">
                    {item.name}
                  </div>
                  <div className="text-xs text-slate-500">
                    {item.quantity} {item.unit}
                    {item.brand ? ` · ${item.brand}` : ""}
                  </div>
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
