import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  CheckSquare,
  Filter,
  LayoutGrid,
  List,
  MapPin,
  Minus,
  Package,
  Plus,
  Search,
  Square,
  Trash2,
  Wrench,
} from "lucide-react";
import { Item, LocationNode, Tag } from "../types";
import { apiFetch } from "../utils/api";
import { StockAdjustSheet, StockReason } from "../components/StockAdjustSheet";

interface InventoryPageProps {
  onStatsChange?: () => void;
}

export function InventoryPage({ onStatsChange }: InventoryPageProps) {
  const [items, setItems] = useState<Item[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 24;

  const [searchParams] = useSearchParams();
  const urlQuery = searchParams.get("q") || "";
  const [q, setQ] = useState(urlQuery);
  const [itemType, setItemType] = useState<string>("");
  const [locationId, setLocationId] = useState<string>("");
  const [tagId, setTagId] = useState<string>("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [loanedOnly, setLoanedOnly] = useState(false);
  const [withoutPhoto, setWithoutPhoto] = useState(false);
  const [sort, setSort] = useState("updated_desc");

  // "Ver todos" from the global search navigates here with ?q=
  useEffect(() => {
    if (urlQuery) {
      setQ(urlQuery);
      setPage(1);
    }
  }, [urlQuery]);
  const [viewMode, setViewMode] = useState<"grid" | "list">("list");
  const [showFilters, setShowFilters] = useState(false);

  const [locations, setLocations] = useState<LocationNode[]>([]);
  const [tags, setTags] = useState<Tag[]>([]);
  const [loading, setLoading] = useState(true);

  const [bulkMode, setBulkMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [bulkLocationId, setBulkLocationId] = useState<string>("");

  useEffect(() => {
    apiFetch<LocationNode[]>("/api/locations").then(setLocations).catch(() => {});
    apiFetch<Tag[]>("/api/tags").then(setTags).catch(() => {});
  }, []);

  const fetchItems = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
        // With a query, the default order is by relevance.
        sort: q.trim() && sort === "updated_desc" ? "relevance" : sort,
      });
      if (q.trim()) params.set("q", q.trim());
      if (itemType) params.set("item_type", itemType);
      if (locationId) params.set("location_id", locationId);
      if (tagId) params.set("tag_id", tagId);
      if (lowStockOnly) params.set("low_stock_only", "true");
      if (loanedOnly) params.set("loaned_only", "true");
      if (withoutPhoto) params.set("without_photo", "true");

      const data = await apiFetch<{
        items: Item[];
        total: number;
      }>(`/api/items?${params.toString()}`);
      setItems(data.items);
      setTotal(data.total);
    } finally {
      setLoading(false);
    }
  }, [
    page,
    q,
    itemType,
    locationId,
    tagId,
    lowStockOnly,
    loanedOnly,
    withoutPhoto,
    sort,
  ]);

  useEffect(() => {
    const timer = setTimeout(fetchItems, 180);
    return () => clearTimeout(timer);
  }, [fetchItems]);

  const [stockItem, setStockItem] = useState<Item | null>(null);

  const adjustStock = async (item: Item, delta: number, reason?: StockReason) => {
    const updated = await apiFetch<Item>(`/api/items/${item.id}/adjust-stock`, {
      method: "POST",
      body: JSON.stringify({
        delta,
        reason: reason ?? (delta > 0 ? "reposicion" : "uso"),
      }),
    });
    setItems((prev) => prev.map((it) => (it.id === item.id ? updated : it)));
    onStatsChange?.();
  };

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleBulkMove = async () => {
    if (!selectedIds.length || !bulkLocationId) return;
    await apiFetch("/api/items/bulk-update", {
      method: "POST",
      body: JSON.stringify({
        item_ids: selectedIds,
        location_id: Number(bulkLocationId),
      }),
    });
    setSelectedIds([]);
    setBulkMode(false);
    fetchItems();
  };

  const handleBulkDelete = async () => {
    if (!selectedIds.length) return;
    if (!confirm(`¿Eliminar ${selectedIds.length} ítems seleccionados?`)) return;
    await apiFetch("/api/items/bulk-update", {
      method: "POST",
      body: JSON.stringify({ item_ids: selectedIds, delete: true }),
    });
    setSelectedIds([]);
    setBulkMode(false);
    fetchItems();
    onStatsChange?.();
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-4">
      {/* Search + Controls */}
      <div className="flex flex-col sm:flex-row gap-2">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            value={q}
            onChange={(e) => {
              setPage(1);
              setQ(e.target.value);
            }}
            placeholder="Buscar herramienta, marca, código, nota..."
            className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
          />
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowFilters((s) => !s)}
            className={`px-3 py-2.5 rounded-xl border text-sm font-medium flex items-center gap-1.5 ${
              showFilters
                ? "bg-[#D97706]/15 border-[#D97706] text-[#D97706]"
                : "bg-white dark:bg-[#1C2024] border-slate-200 dark:border-slate-800"
            }`}
          >
            <Filter className="w-4 h-4" />
            Filtros
          </button>

          <button
            type="button"
            onClick={() => {
              setBulkMode((b) => !b);
              setSelectedIds([]);
            }}
            className={`px-3 py-2.5 rounded-xl border text-sm font-medium ${
              bulkMode
                ? "bg-[#2563EB]/15 border-[#2563EB] text-[#2563EB]"
                : "bg-white dark:bg-[#1C2024] border-slate-200 dark:border-slate-800"
            }`}
          >
            Lote
          </button>

          <div className="flex rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#1C2024] p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("list")}
              className={`p-2 rounded-lg ${
                viewMode === "list"
                  ? "bg-slate-100 dark:bg-slate-800 text-[#D97706]"
                  : "text-slate-400"
              }`}
              aria-label="Vista lista"
            >
              <List className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              className={`p-2 rounded-lg ${
                viewMode === "grid"
                  ? "bg-slate-100 dark:bg-slate-800 text-[#D97706]"
                  : "text-slate-400"
              }`}
              aria-label="Vista grilla"
            >
              <LayoutGrid className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Quick Type Pills */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {[
          { val: "", label: `Todos (${total})` },
          { val: "asset", label: "Herramientas / Activos" },
          { val: "consumable", label: "Consumibles" },
        ].map((tab) => (
          <button
            key={tab.val}
            type="button"
            onClick={() => {
              setPage(1);
              setItemType(tab.val);
            }}
            className={`px-3 py-1.5 rounded-full font-medium transition-colors ${
              itemType === tab.val
                ? "bg-[#14171A] text-white dark:bg-[#D97706]"
                : "bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-300"
            }`}
          >
            {tab.label}
          </button>
        ))}

        <button
          type="button"
          onClick={() => {
            setPage(1);
            setLowStockOnly((v) => !v);
          }}
          className={`px-3 py-1.5 rounded-full font-medium border ${
            lowStockOnly
              ? "bg-amber-500/15 border-amber-500 text-amber-700 dark:text-amber-300"
              : "bg-white dark:bg-[#1C2024] border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-300"
          }`}
        >
          Stock bajo
        </button>

        <button
          type="button"
          onClick={() => {
            setPage(1);
            setLoanedOnly((v) => !v);
          }}
          className={`px-3 py-1.5 rounded-full font-medium border ${
            loanedOnly
              ? "bg-blue-500/15 border-blue-500 text-blue-700 dark:text-blue-300"
              : "bg-white dark:bg-[#1C2024] border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-300"
          }`}
        >
          Prestados
        </button>
      </div>

      {/* Extended Filters */}
      {showFilters && (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 grid grid-cols-1 sm:grid-cols-4 gap-3 text-sm">
          <div>
            <label className="block text-xs text-slate-500 mb-1">
              Ubicación
            </label>
            <select
              value={locationId}
              onChange={(e) => {
                setPage(1);
                setLocationId(e.target.value);
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-transparent"
            >
              <option value="">Todas</option>
              {locations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.full_path}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs text-slate-500 mb-1">
              Etiqueta
            </label>
            <select
              value={tagId}
              onChange={(e) => {
                setPage(1);
                setTagId(e.target.value);
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-transparent"
            >
              <option value="">Todas</option>
              {tags.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs text-slate-500 mb-1">Ordenar</label>
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-transparent"
            >
              <option value="updated_desc">{q.trim() ? "Relevancia" : "Recientes"}</option>
              <option value="name_asc">Nombre (A-Z)</option>
              <option value="quantity_asc">Menor stock</option>
              <option value="created_desc">Últimos agregados</option>
            </select>
          </div>

          <div className="flex items-end">
            <label className="flex items-center gap-2 cursor-pointer py-2">
              <input
                type="checkbox"
                checked={withoutPhoto}
                onChange={(e) => {
                  setPage(1);
                  setWithoutPhoto(e.target.checked);
                }}
                className="rounded accent-[#D97706]"
              />
              <span>Solo sin foto</span>
            </label>
          </div>
        </div>
      )}

      {/* Bulk Action Bar */}
      {bulkMode && selectedIds.length > 0 && (
        <div className="bg-[#2563EB] text-white rounded-2xl p-3 flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-semibold">
            {selectedIds.length} seleccionados
          </span>
          <div className="flex items-center gap-2">
            <select
              value={bulkLocationId}
              onChange={(e) => setBulkLocationId(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-white/15 text-white text-xs"
            >
              <option value="" className="text-black">
                Mover a ubicación...
              </option>
              {locations.map((loc) => (
                <option key={loc.id} value={loc.id} className="text-black">
                  {loc.full_path}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleBulkMove}
              disabled={!bulkLocationId}
              className="px-3 py-1.5 rounded-lg bg-white text-[#2563EB] font-semibold text-xs disabled:opacity-50"
            >
              Mover
            </button>
            <button
              type="button"
              onClick={handleBulkDelete}
              className="p-1.5 rounded-lg bg-red-600 text-white"
              aria-label="Eliminar seleccionados"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Items List / Grid */}
      {loading && items.length === 0 ? (
        <div className="py-12 text-center text-sm text-slate-500">
          Cargando inventario...
        </div>
      ) : items.length === 0 ? (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-8 text-center space-y-3">
          <Package className="w-10 h-10 mx-auto text-slate-400" />
          <div className="font-semibold">No hay ítems que coincidan</div>
          <Link
            to="/add"
            className="inline-block px-4 py-2 rounded-xl bg-[#D97706] text-white text-sm font-semibold"
          >
            + Agregar primer ítem
          </Link>
        </div>
      ) : viewMode === "list" ? (
        <div className="space-y-2">
          {items.map((item) => (
            <div
              key={item.id}
              className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3 flex items-center gap-3"
            >
              {bulkMode && (
                <button
                  type="button"
                  onClick={() => toggleSelect(item.id)}
                  className="text-[#2563EB]"
                >
                  {selectedIds.includes(item.id) ? (
                    <CheckSquare className="w-5 h-5" />
                  ) : (
                    <Square className="w-5 h-5 text-slate-400" />
                  )}
                </button>
              )}

              <Link
                to={`/items/${item.id}`}
                className="w-14 h-14 rounded-xl bg-slate-100 dark:bg-slate-800 overflow-hidden shrink-0 flex items-center justify-center"
              >
                {item.photo_path ? (
                  <img
                    src={`/api/media/photos/${item.photo_path}`}
                    alt={item.name}
                    className="w-full h-full object-cover"
                    loading="lazy"
                  />
                ) : item.item_type === "asset" ? (
                  <Wrench className="w-6 h-6 text-slate-400" />
                ) : (
                  <Package className="w-6 h-6 text-slate-400" />
                )}
              </Link>

              <div className="flex-1 min-w-0">
                <Link
                  to={`/items/${item.id}`}
                  className="font-semibold text-sm block truncate hover:text-[#D97706]"
                >
                  {item.name}
                </Link>
                <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                  {[item.brand, item.model].filter(Boolean).join(" · ") ||
                    (item.item_type === "asset" ? "Herramienta" : "Consumible")}
                </div>
                {item.location_path && (
                  <div className="mt-1 flex items-center gap-1 text-[11px] text-[#2563EB] dark:text-blue-400 truncate">
                    <MapPin className="w-3 h-3 shrink-0" />
                    <span className="truncate">{item.location_path}</span>
                  </div>
                )}
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  {item.is_low_stock && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300">
                      <AlertTriangle className="w-3 h-3" />
                      Stock bajo
                    </span>
                  )}
                  {item.is_loaned && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-500/15 text-blue-700 dark:text-blue-300">
                      Prestado a {item.active_loan?.borrower_name}
                    </span>
                  )}
                </div>
              </div>

              {/* Quick +/- stock for consumables */}
              {item.item_type === "consumable" ? (
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => adjustStock(item, -1)}
                    className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-slate-800 flex items-center justify-center active:scale-95"
                    aria-label="Restar 1"
                  >
                    <Minus className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setStockItem(item)}
                    className="min-w-10 px-1 py-1 text-center text-xs font-bold rounded-lg underline decoration-dotted underline-offset-4"
                    title="Registrar uso, reposición o conteo"
                  >
                    {item.quantity} {item.unit}
                  </button>
                  <button
                    type="button"
                    onClick={() => adjustStock(item, 1)}
                    className="w-8 h-8 rounded-lg bg-[#D97706]/15 text-[#D97706] flex items-center justify-center active:scale-95"
                    aria-label="Sumar 1"
                  >
                    <Plus className="w-4 h-4" />
                  </button>
                </div>
              ) : (
                <div className="text-xs font-medium text-slate-500 shrink-0">
                  {item.quantity} {item.unit}
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3">
          {items.map((item) => (
            <Link
              key={item.id}
              to={`/items/${item.id}`}
              className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl overflow-hidden flex flex-col hover:border-[#D97706] transition-colors"
            >
              <div className="aspect-square bg-slate-100 dark:bg-slate-800 relative flex items-center justify-center">
                {item.photo_path ? (
                  <img
                    src={`/api/media/photos/${item.photo_path}`}
                    alt={item.name}
                    className="w-full h-full object-cover"
                    loading="lazy"
                  />
                ) : item.item_type === "asset" ? (
                  <Wrench className="w-8 h-8 text-slate-400" />
                ) : (
                  <Package className="w-8 h-8 text-slate-400" />
                )}
                {item.is_low_stock && (
                  <span className="absolute top-2 left-2 px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-500 text-white">
                    Bajo
                  </span>
                )}
                {item.is_loaned && (
                  <span className="absolute top-2 right-2 px-2 py-0.5 rounded-full text-[10px] font-bold bg-[#2563EB] text-white">
                    Prestado
                  </span>
                )}
              </div>
              <div className="p-3 space-y-1">
                <div className="font-semibold text-sm truncate">
                  {item.name}
                </div>
                <div className="text-xs text-slate-500 truncate">
                  {item.quantity} {item.unit}
                  {item.brand ? ` · ${item.brand}` : ""}
                </div>
                {item.location_path && (
                  <div className="text-[11px] text-[#2563EB] dark:text-blue-400 truncate">
                    {item.location_path}
                  </div>
                )}
              </div>
            </Link>
          ))}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-2 pt-2">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-800 text-xs disabled:opacity-40"
          >
            Anterior
          </button>
          <span className="text-xs text-slate-500">
            Página {page} de {totalPages}
          </span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-800 text-xs disabled:opacity-40"
          >
            Siguiente
          </button>
        </div>
      )}
      {stockItem && (
        <StockAdjustSheet
          name={stockItem.name}
          quantity={stockItem.quantity}
          unit={stockItem.unit}
          onClose={() => setStockItem(null)}
          onConfirm={(delta, reason) => adjustStock(stockItem, delta, reason)}
        />
      )}
    </div>
  );
}
