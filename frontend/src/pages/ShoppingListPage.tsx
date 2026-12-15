import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Copy, ShoppingCart } from "lucide-react";
import { Item } from "../types";
import { apiFetch } from "../utils/api";

interface ShoppingListPageProps {
  onStatsChange?: () => void;
}

export function ShoppingListPage({ onStatsChange }: ShoppingListPageProps) {
  const [items, setItems] = useState<Item[]>([]);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const res = await apiFetch<{ items: Item[] }>(
        "/api/items?low_stock_only=true&page_size=200"
      );
      setItems(res.items);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleRestock = async (item: Item) => {
    const target = item.min_quantity !== null ? item.min_quantity + 1 : item.quantity + 1;
    const delta = Math.max(1, Math.ceil(target - item.quantity));
    await apiFetch(`/api/items/${item.id}/adjust-stock`, {
      method: "POST",
      body: JSON.stringify({ delta, reason: "reposicion" }),
    });
    onStatsChange?.();
    load();
  };

  const handleCopyWhatsApp = async () => {
    const lines = items.map((i) => {
      const missing =
        i.min_quantity !== null
          ? Math.max(1, Math.ceil(i.min_quantity - i.quantity + 1))
          : 1;
      return `• ${i.name}${i.brand ? ` (${i.brand})` : ""} — faltan ~${missing} ${i.unit}`;
    });
    const text = `*Lista de Compras — Inventario del Hogar*\n${lines.join("\n")}`;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-bold">Lista de Compras</h1>
          <p className="text-xs text-slate-500">
            Consumibles con stock igual o inferior al mínimo
          </p>
        </div>

        {items.length > 0 && (
          <button
            type="button"
            onClick={handleCopyWhatsApp}
            className="px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold flex items-center gap-1.5"
          >
            {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
            {copied ? "Copiado" : "Copiar lista"}
          </button>
        )}
      </div>

      {loading ? (
        <div className="py-10 text-center text-sm text-slate-500">
          Cargando...
        </div>
      ) : items.length === 0 ? (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-8 text-center space-y-2">
          <ShoppingCart className="w-10 h-10 mx-auto text-emerald-500" />
          <div className="font-semibold">¡Todo abastecido!</div>
          <p className="text-xs text-slate-500">
            No hay consumibles bajo su stock mínimo.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((item) => {
            const suggested =
              item.min_quantity !== null
                ? Math.max(1, Math.ceil(item.min_quantity - item.quantity + 1))
                : 1;
            return (
              <div
                key={item.id}
                className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3 flex items-center justify-between gap-3"
              >
                <div className="min-w-0">
                  <Link
                    to={`/items/${item.id}`}
                    className="font-semibold text-sm hover:text-[#D97706] block truncate"
                  >
                    {item.name}
                  </Link>
                  <div className="text-xs text-slate-500">
                    Actual: <strong>{item.quantity}</strong> {item.unit} ·
                    Mínimo: {item.min_quantity} {item.unit}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => handleRestock(item)}
                  className="px-3 py-2 rounded-xl bg-[#D97706] text-white text-xs font-semibold shrink-0"
                >
                  Marcar repuesto (+{suggested})
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
