import { useEffect, useRef, useState } from "react";
import { CheckCircle2, ChevronDown } from "lucide-react";
import {
  AiCapturedItem,
  AiMatches,
  AiRefineResponse,
  ChatTurn,
  Item,
  ItemCondition,
  ItemSuggestion,
  ItemType,
  LocationNode,
  Tag,
} from "../types";
import { apiFetch, ApiError } from "../utils/api";
import { AiRefineChat } from "./AiRefineChat";

type Action = "create" | "add" | "skip";

interface Draft {
  id: number;
  action: Action;
  /** Existing item that receives the stock when action is "add". */
  targetId: number | null;
  name: string;
  brand: string;
  model: string;
  itemType: ItemType;
  quantity: string;
  unit: string;
  condition: ItemCondition;
  serialNumber: string;
  barcode: string;
  purchaseDate: string;
  purchasePrice: string;
  warrantyUntil: string;
  notes: string;
  tagIds: number[];
  /** "" follows the location chosen for all. */
  locationId: string;
  crop: string | null;
  photoIndex: number;
  wholePhoto: boolean;
  matches: AiMatches["similar_items"];
  /** Set once the item exists, so a retry never creates it twice. */
  itemId: number | null;
  saved: boolean;
  error: string | null;
}

const text = (value: unknown) => (value === null || value === undefined ? "" : String(value));

function candidates(m: AiMatches): AiMatches["similar_items"] {
  return [...m.barcode_matches, ...m.similar_items];
}

function fromSuggestion(m: AiMatches) {
  const s = m.suggestion;
  return {
    name: text(s.name),
    brand: text(s.brand),
    model: text(s.model),
    itemType: s.item_type ?? ("asset" as ItemType),
    quantity: s.quantity ? String(s.quantity) : "1",
    unit: s.unit || "unid",
    condition: s.condition ?? ("bueno" as ItemCondition),
    serialNumber: text(s.serial_number),
    barcode: text(s.barcode),
    purchaseDate: text(s.purchase_date),
    purchasePrice: text(s.purchase_price),
    warrantyUntil: text(s.warranty_until),
    notes: text(s.notes),
    tagIds: m.tag_ids,
    matches: candidates(m),
  };
}

/** The existing item to add stock to: the one already chosen while it is still a match. */
function pickTarget(matches: Draft["matches"], current: number | null): number | null {
  return matches.some((m) => m.id === current) ? current : matches[0]?.id ?? null;
}

/** Empty means one; NaN or negative numbers are for the caller to refuse. */
const quantityOf = (d: Draft) => (d.quantity.trim() === "" ? 1 : Number(d.quantity));

function problemOf(d: Draft): string | null {
  const quantity = quantityOf(d);
  if (d.action === "create" && !d.name.trim()) return "Falta el nombre.";
  if (d.action === "add" && !d.targetId) return "Elige a qué ítem sumar.";
  if (!Number.isFinite(quantity) || quantity < 0 || (d.action === "add" && quantity === 0)) {
    return "Revisa la cantidad.";
  }
  if (d.action === "create" && d.purchasePrice && !(Number(d.purchasePrice) >= 0)) return "Revisa el precio.";
  return null;
}

/** For the AI, which refuses negative numbers: what is not valid yet goes as unknown. */
const validOrNull = (value: string) => (value.trim() && Number(value) >= 0 ? Number(value) : null);

function toDraft(item: AiCapturedItem, id: number): Draft {
  return {
    id,
    ...fromSuggestion(item),
    action: "create",
    targetId: pickTarget(candidates(item), null),
    locationId: "",
    crop: item.photo,
    photoIndex: item.photo_index,
    wholePhoto: item.photo === null,
    itemId: null,
    saved: false,
    error: null,
  };
}

function cropFile(dataUrl: string): File {
  const bytes = Uint8Array.from(atob(dataUrl.split(",", 2)[1]), (c) => c.charCodeAt(0));
  return new File([bytes], "recorte.webp", { type: "image/webp" });
}

const FIELD =
  "w-full px-2.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-sm";

/** One card per object the AI found in a photo; saves them all at once. */
export function MultiItemReview({
  items,
  files,
  tags,
  locations,
  locationId,
  onLocationChange,
  onSaved,
  onSingle,
  onCancel,
}: {
  items: AiCapturedItem[];
  /** The files that were analyzed, for objects without a crop. */
  files: File[];
  tags: Tag[];
  locations: LocationNode[];
  /** Shared with the form, so it survives for the next photo. */
  locationId: string;
  onLocationChange: (id: string) => void;
  /** Every card was saved or skipped. */
  onSaved: (count: number) => void;
  /** The user says it is all one product. */
  onSingle: () => void;
  onCancel: () => void;
}) {
  const [drafts, setDrafts] = useState<Draft[]>(() => items.map(toDraft));
  const [openId, setOpenId] = useState<number | null>(null);
  const [zoomId, setZoomId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  // Cards whose chat is waiting for the AI: saving now would lose the answer.
  const [refining, setRefining] = useState(0);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const [previews, setPreviews] = useState<Array<string | null>>([]);
  useEffect(() => {
    const urls = files.map((f) => (f.type.startsWith("image/") ? URL.createObjectURL(f) : null));
    setPreviews(urls);
    return () => urls.forEach((url) => url && URL.revokeObjectURL(url));
  }, [files]);

  const patch = (id: number, change: Partial<Draft>) =>
    setDrafts((all) => all.map((d) => (d.id === id ? { ...d, ...change } : d)));

  const photoOf = (d: Draft): File | null => {
    if (d.crop && !d.wholePhoto) return cropFile(d.crop);
    const file = files[d.photoIndex];
    return file?.type.startsWith("image/") ? file : null;
  };

  const pending = drafts.filter((d) => !d.saved && d.action !== "skip");
  const started = drafts.some((d) => d.saved || d.itemId !== null);
  const problems = pending.filter((d) => problemOf(d) !== null).length;

  const saveOne = async (d: Draft) => {
    if (d.action === "add") {
      await apiFetch(`/api/items/${d.targetId}/adjust-stock`, {
        method: "POST",
        body: JSON.stringify({ delta: quantityOf(d), reason: "reposicion" }),
      });
      return;
    }
    let itemId = d.itemId;
    if (itemId === null) {
      const location = d.locationId || locationId;
      const created = await apiFetch<Item>("/api/items", {
        method: "POST",
        body: JSON.stringify({
          item_type: d.itemType,
          name: d.name.trim(),
          brand: d.brand || null,
          model: d.model || null,
          serial_number: d.serialNumber || null,
          barcode: d.barcode || null,
          location_id: location ? Number(location) : null,
          quantity: quantityOf(d),
          unit: d.unit || "unid",
          condition: d.condition,
          purchase_date: d.purchaseDate || null,
          purchase_price: d.purchasePrice ? Number(d.purchasePrice) : null,
          warranty_until: d.warrantyUntil || null,
          notes: d.notes || null,
          tag_ids: d.tagIds,
        }),
      });
      itemId = created.id;
      patch(d.id, { itemId });
    }
    const photo = photoOf(d);
    if (photo) {
      const fd = new FormData();
      fd.append("file", photo);
      await apiFetch(`/api/items/${itemId}/photo`, { method: "POST", body: fd });
    }
  };

  const save = async () => {
    setSaving(true);
    let failed = 0;
    // One at a time: the server is a phone, and a failure must not hide the others.
    for (const [index, d] of pending.entries()) {
      setProgress({ done: index + 1, total: pending.length });
      try {
        await saveOne(d);
        patch(d.id, { saved: true, error: null });
      } catch (err) {
        failed += 1;
        patch(d.id, { error: err instanceof ApiError ? err.message : "No se pudo guardar" });
      }
    }
    setSaving(false);
    // The user may have left for another page while the last ones were saved.
    if (failed === 0 && mounted.current) onSaved(drafts.filter((d) => d.saved).length + pending.length);
  };

  const refine = (d: Draft) => async (message: string, history: ChatTurn[]) => {
    const current: ItemSuggestion = {
      name: d.name || null,
      brand: d.brand || null,
      model: d.model || null,
      serial_number: d.serialNumber || null,
      barcode: d.barcode || null,
      item_type: d.itemType,
      unit: d.unit || null,
      quantity: validOrNull(d.quantity),
      condition: d.condition,
      purchase_date: d.purchaseDate || null,
      purchase_price: validOrNull(d.purchasePrice),
      warranty_until: d.warrantyUntil || null,
      notes: d.notes || null,
      suggested_tags: tags.filter((t) => d.tagIds.includes(t.id)).map((t) => t.name),
      confidence: null,
    };
    const fd = new FormData();
    const photo = photoOf(d);
    if (photo) fd.append("files", photo);
    fd.append("suggestion", JSON.stringify(current));
    fd.append("message", message);
    fd.append("history", JSON.stringify(history));
    setRefining((n) => n + 1);
    try {
      const res = await apiFetch<AiRefineResponse>("/api/ai/refine", { method: "POST", body: fd });
      const next = fromSuggestion(res);
      setDrafts((all) =>
        all.map((x) => {
          if (x.id !== d.id) return x;
          const targetId = pickTarget(next.matches, x.targetId);
          return { ...x, ...next, targetId, action: x.action === "add" && !targetId ? "create" : x.action };
        })
      );
      return res.reply;
    } finally {
      setRefining((n) => n - 1);
    }
  };

  const input = (d: Draft, label: string, key: keyof Draft, type = "text") => (
    <label className="block text-xs text-slate-500">
      {label}
      <input
        type={type}
        step={type === "number" ? "any" : undefined}
        min={type === "number" ? "0" : undefined}
        value={d[key] as string}
        onChange={(e) => patch(d.id, { [key]: e.target.value })}
        className={`${FIELD} text-[#14171A] dark:text-[#F7F8FA]`}
      />
    </label>
  );

  return (
    <div className="space-y-3">
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
        <div>
          <h2 className="font-bold text-sm">{drafts.length} objetos en la foto</h2>
          <p className="text-xs text-slate-500">Revisa cada ficha antes de guardar.</p>
        </div>
        <label className="block text-xs text-slate-500">
          Ubicación para todos
          <select value={locationId} disabled={saving} onChange={(e) => onLocationChange(e.target.value)} className={FIELD}>
            <option value="">Sin ubicación asignada</option>
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.full_path}
              </option>
            ))}
          </select>
        </label>
        {!started && !saving && (
          <button type="button" onClick={onSingle} className="py-2 text-left text-xs text-[#7C3AED] dark:text-violet-300 underline">
            Es un solo objeto: analizar de nuevo
          </button>
        )}
      </div>

      {drafts.map((d, index) => {
        const src = d.crop && !d.wholePhoto ? d.crop : previews[d.photoIndex];
        const open = openId === d.id;
        const target = d.matches.find((m) => m.id === d.targetId);
        const locked = d.saved || d.itemId !== null || saving;
        const problem = d.saved || d.action === "skip" ? null : problemOf(d);
        const zoomed = zoomId === d.id;
        return (
          <section
            key={d.id}
            aria-label={d.name || `Objeto ${index + 1}`}
            className={`bg-white dark:bg-[#1C2024] border rounded-2xl p-3 space-y-3 ${
              d.error ? "border-red-400" : "border-slate-200 dark:border-slate-800"
            } ${d.action === "skip" || d.saved ? "opacity-60" : ""}`}
          >
            <div className="flex gap-3">
              {src ? (
                <button
                  type="button"
                  aria-label={zoomed ? "Achicar la foto" : "Ampliar la foto"}
                  aria-expanded={zoomed}
                  onClick={() => setZoomId(zoomed ? null : d.id)}
                  className="w-20 h-20 shrink-0"
                >
                  <img src={src} alt="" className="w-full h-full rounded-xl object-contain bg-slate-100 dark:bg-slate-800" />
                </button>
              ) : (
                <div className="w-20 h-20 rounded-xl bg-slate-100 dark:bg-slate-800 shrink-0" />
              )}
              <fieldset disabled={locked} className="flex-1 min-w-0 space-y-2">
                {d.action === "add" && target ? (
                  <p className="text-sm font-semibold py-1">Sumar a {target.name}</p>
                ) : (
                <input
                  aria-label="Nombre"
                  aria-invalid={d.action === "create" && !d.name.trim()}
                  value={d.name}
                  onChange={(e) => patch(d.id, { name: e.target.value })}
                  placeholder="Nombre *"
                  className={`${FIELD} font-semibold ${d.name.trim() || d.action === "skip" ? "" : "border-red-400 dark:border-red-500"}`}
                />
                )}
                <div className="flex items-center gap-2">
                  {d.action === "add" ? (
                    <span className="flex-1 text-xs text-slate-500">Cantidad a sumar</span>
                  ) : (
                    <input
                      aria-label="Marca"
                      value={d.brand}
                      onChange={(e) => patch(d.id, { brand: e.target.value })}
                      placeholder="Marca"
                      className={FIELD}
                    />
                  )}
                  <input
                    aria-label="Cantidad"
                    aria-invalid={problem === "Revisa la cantidad."}
                    type="number"
                    min="0"
                    step="any"
                    value={d.quantity}
                    onChange={(e) => patch(d.id, { quantity: e.target.value })}
                    className={`${FIELD} max-w-20`}
                  />
                </div>
              </fieldset>
            </div>

            {zoomed && src && (
              <img src={src} alt={d.name} className="w-full max-h-96 rounded-xl object-contain bg-slate-100 dark:bg-slate-800" />
            )}

            {d.saved ? (
              <p className="text-xs text-emerald-700 dark:text-emerald-400 flex items-center gap-1">
                <CheckCircle2 className="w-4 h-4" /> {d.action === "add" ? "Stock sumado" : "Guardado"}
              </p>
            ) : (
              <>
                <fieldset disabled={locked} className="flex flex-wrap gap-2">
                  <select
                    aria-label="Qué hacer"
                    value={d.action}
                    onChange={(e) => patch(d.id, { action: e.target.value as Action })}
                    className={`${FIELD} flex-1 min-w-40`}
                  >
                    <option value="create">Crear ítem nuevo</option>
                    {d.matches.length > 0 && <option value="add">Sumar al stock de…</option>}
                    <option value="skip">Omitir</option>
                  </select>
                  {d.action === "add" && (
                    <select
                      aria-label="Ítem existente"
                      value={d.targetId ?? ""}
                      onChange={(e) => patch(d.id, { targetId: Number(e.target.value) })}
                      className={`${FIELD} flex-1 min-w-40`}
                    >
                      {d.matches.map((m) => (
                        <option key={m.id} value={m.id}>
                          {[m.name, m.brand].filter(Boolean).join(" · ")} ({m.quantity} {m.unit})
                        </option>
                      ))}
                    </select>
                  )}
                </fieldset>
                {d.action === "create" && target && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">
                    Ya tienes uno parecido: {[target.name, target.brand].filter(Boolean).join(" · ")}.
                  </p>
                )}
              </>
            )}

            {d.action === "create" && !d.saved && (
              <button
                type="button"
                aria-expanded={open}
                onClick={() => setOpenId(open ? null : d.id)}
                className="py-2 text-xs font-semibold flex items-center gap-1 text-[#2563EB]"
              >
                <ChevronDown className={`w-4 h-4 transition-transform ${open ? "rotate-180" : ""}`} />
                {open ? "Ocultar detalles" : "Más detalles"}
              </button>
            )}

            {/* Hidden rather than removed, so an open chat keeps its conversation. */}
            {d.action === "create" && !d.saved && (
              <fieldset disabled={locked} hidden={!open} className="space-y-3">
                <div className="grid grid-cols-2 gap-2">
                  <label className="block text-xs text-slate-500">
                    Tipo
                    <select
                      value={d.itemType}
                      onChange={(e) => patch(d.id, { itemType: e.target.value as ItemType })}
                      className={FIELD}
                    >
                      <option value="asset">Herramienta / Activo</option>
                      <option value="consumable">Consumible</option>
                    </select>
                  </label>
                  <label className="block text-xs text-slate-500">
                    Estado
                    <select
                      value={d.condition}
                      onChange={(e) => patch(d.id, { condition: e.target.value as ItemCondition })}
                      className={FIELD}
                    >
                      <option value="nuevo">Nuevo</option>
                      <option value="bueno">Bueno</option>
                      <option value="usado">Usado</option>
                      <option value="reparar">Por reparar</option>
                      <option value="danado">Dañado</option>
                    </select>
                  </label>
                  {input(d, "Modelo", "model")}
                  {input(d, "Unidad", "unit")}
                  {input(d, "N° de serie", "serialNumber")}
                  {input(d, "Código de barras", "barcode")}
                  {input(d, "Fecha de compra", "purchaseDate", "date")}
                  {input(d, "Precio (CLP)", "purchasePrice", "number")}
                  {input(d, "Garantía hasta", "warrantyUntil", "date")}
                  <label className="block text-xs text-slate-500">
                    Ubicación
                    <select
                      value={d.locationId}
                      onChange={(e) => patch(d.id, { locationId: e.target.value })}
                      className={FIELD}
                    >
                      <option value="">La de todos</option>
                      {locations.map((l) => (
                        <option key={l.id} value={l.id}>
                          {l.full_path}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {input(d, "Notas", "notes")}
                {tags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {tags.map((t) => {
                      const on = d.tagIds.includes(t.id);
                      return (
                        <button
                          key={t.id}
                          type="button"
                          aria-pressed={on}
                          onClick={() =>
                            patch(d.id, {
                              tagIds: on ? d.tagIds.filter((x) => x !== t.id) : [...d.tagIds, t.id],
                            })
                          }
                          className={`px-2 py-1 rounded-lg text-xs border ${
                            on ? "bg-[#2563EB] text-white border-[#2563EB]" : "border-slate-300 dark:border-slate-700"
                          }`}
                        >
                          {t.name}
                        </button>
                      );
                    })}
                  </div>
                )}
                {d.crop && d.itemId === null && (
                  <label className="flex items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={d.wholePhoto}
                      onChange={(e) => patch(d.id, { wholePhoto: e.target.checked })}
                    />
                    Usar la foto completa
                  </label>
                )}
                <AiRefineChat onSend={refine(d)} disabled={locked} placeholder="Ej.: la marca es Stanley" />
              </fieldset>
            )}

            {problem && <p className="text-xs text-red-600 dark:text-red-400">{problem}</p>}
            {d.itemId !== null && !d.saved && !saving && (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
                {d.crop && (
                  <label className="flex items-center gap-2 py-2">
                    <input
                      type="checkbox"
                      checked={d.wholePhoto}
                      onChange={(e) => patch(d.id, { wholePhoto: e.target.checked })}
                    />
                    Usar la foto completa
                  </label>
                )}
                <button
                  type="button"
                  onClick={() => patch(d.id, { saved: true, error: null })}
                  className="py-2 underline"
                >
                  Dejarlo sin foto
                </button>
              </div>
            )}
            {d.error && (
              <p role="alert" className="text-xs text-red-600 dark:text-red-400">
                {d.itemId ? "El ítem se creó, pero falló su foto: " : ""}
                {d.error}
              </p>
            )}
          </section>
        );
      })}

      {problems > 0 && (
        <p role="status" className="text-xs text-red-600 dark:text-red-400 text-right">
          {problems === 1 ? "Hay una ficha por corregir." : `Hay ${problems} fichas por corregir.`}
        </p>
      )}
      <div className="flex gap-2">
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          className="px-4 py-3 rounded-xl border border-slate-300 dark:border-slate-700 text-sm font-semibold disabled:opacity-50"
        >
          {started ? "Terminar" : "Descartar"}
        </button>
        <button
          type="button"
          onClick={save}
          disabled={saving || pending.length === 0 || problems > 0 || refining > 0}
          className="flex-1 py-3 rounded-xl bg-[#D97706] text-white text-sm font-semibold disabled:opacity-50"
        >
          {saving
            ? `Guardando ${progress.done} de ${progress.total}...`
            : refining > 0
            ? "Esperando a la IA..."
            : drafts.some((d) => d.error)
            ? `Reintentar ${pending.length}`
            : `Guardar ${pending.length} ${pending.length === 1 ? "ítem" : "ítems"}`}
        </button>
      </div>
    </div>
  );
}
