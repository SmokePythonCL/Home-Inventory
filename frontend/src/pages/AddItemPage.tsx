import { FormEvent, lazy, Suspense, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Barcode,
  Camera,
  CheckCircle2,
  ImageIcon,
  Nfc,
  Package,
  Paperclip,
  Plus,
  QrCode,
  Sparkles,
  Wrench,
  Zap,
} from "lucide-react";
import { AiRefineChat } from "../components/AiRefineChat";
import { MultiItemReview } from "../components/MultiItemReview";
import { PhotoPicker } from "../components/PhotoPicker";
import {
  AiCapturedItem,
  AiCaptureResponse,
  AiRefineResponse,
  ChatTurn,
  Item,
  ItemSuggestion,
  ItemCondition,
  ItemType,
  LocationNode,
  StatsResponse,
  Tag,
} from "../types";
import { apiFetch, ApiError } from "../utils/api";
import {
  extractLocationShortCode,
  isWebNfcSupported,
  scanLocationNfcTag,
} from "../utils/nfc";

const BarcodeScanner = lazy(() =>
  import("../components/BarcodeScanner").then((m) => ({
    default: m.BarcodeScanner,
  }))
);

interface AddItemPageProps {
  onStatsChange?: () => void;
}

export function AddItemPage({ onStatsChange }: AddItemPageProps) {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const [locations, setLocations] = useState<LocationNode[]>([]);
  const [tags, setTags] = useState<Tag[]>([]);

  const [itemType, setItemType] = useState<ItemType>("asset");
  const [name, setName] = useState("");
  const [brand, setBrand] = useState("");
  const [model, setModel] = useState("");
  const [serialNumber, setSerialNumber] = useState("");
  const [barcode, setBarcode] = useState("");
  const [locationId, setLocationId] = useState<string>(
    searchParams.get("locationId") || ""
  );
  const [quantity, setQuantity] = useState("1");
  const [unit, setUnit] = useState("unid");
  const [minQuantity, setMinQuantity] = useState("");
  const [condition, setCondition] = useState<ItemCondition>("bueno");
  const [warrantyUntil, setWarrantyUntil] = useState("");
  const [notes, setNotes] = useState("");
  const [selectedTags, setSelectedTags] = useState<number[]>([]);
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [photoPreview, setPhotoPreview] = useState<string | null>(null);
  // A picture found on the web; it becomes the main photo and the taken one is kept as attachment.
  const [catalogPhoto, setCatalogPhoto] = useState<{ url: string; thumbnail: string | null } | null>(null);
  const [showPhotoPicker, setShowPhotoPicker] = useState(false);
  const [purchaseDate, setPurchaseDate] = useState("");
  const [purchasePrice, setPurchasePrice] = useState("");

  // AI capture: main photo + up to 3 extra files (label, serial plate, receipt).
  const [aiEnabled, setAiEnabled] = useState(false);
  const [extraFiles, setExtraFiles] = useState<File[]>([]);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiFilled, setAiFilled] = useState<string[]>([]);
  const [aiSimilar, setAiSimilar] = useState<AiCapturedItem["similar_items"]>([]);
  const [aiAuto, setAiAuto] = useState(false);
  // Bumped by every capture and photo change, so a late reply for an old photo is dropped.
  const aiRequest = useRef(0);
  const autoAnalyzed = useRef<File | null>(null);
  // Undoes what the last capture wrote, field by field, unless the user edited it since.
  const undoAiFill = useRef<Array<() => void>>([]);
  // Several objects in the photo: they are reviewed apart from the form.
  const [detected, setDetected] = useState<{ items: AiCapturedItem[]; files: File[] } | null>(null);
  // Set after a capture; the chat that refines it remounts with a new capture.
  const [aiCaptureId, setAiCaptureId] = useState(0);

  const [burstMode, setBurstMode] = useState(false);
  const [burstCount, setBurstCount] = useState(0);

  const [showScanner, setShowScanner] = useState(false);
  const [showLocationQrScanner, setShowLocationQrScanner] = useState(false);
  const [barcodeMatch, setBarcodeMatch] = useState<Item | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [scanningNfc, setScanningNfc] = useState(false);

  useEffect(() => {
    apiFetch<LocationNode[]>("/api/locations").then(setLocations).catch(() => {});
    apiFetch<Tag[]>("/api/tags").then(setTags).catch(() => {});
    apiFetch<StatsResponse>("/api/stats")
      .then((st) => {
        setAiEnabled(st.ai_enabled);
        setAiAuto(st.ai_enabled && st.ai_auto_capture);
      })
      .catch(() => {});
  }, []);

  // After the render that cleared the previous photo's data, so the capture sees a clean form.
  // Also when the setting arrives after the photo, on a slow network.
  useEffect(() => {
    if (!photoFile || !aiAuto || autoAnalyzed.current === photoFile) return;
    autoAnalyzed.current = photoFile;
    void runAiCapture([photoFile, ...extraFiles]);
    // Only a new photo starts it; adding a label later is analyzed with the button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [photoFile, aiAuto]);

  const forgetCapture = () => {
    undoAiFill.current = [];
    setAiFilled([]);
    setAiSimilar([]);
    setAiCaptureId(0);
  };

  const resetAi = () => {
    forgetCapture();
    setExtraFiles([]);
  };

  const handlePhotoChange = (file: File | null) => {
    setPhotoFile(file);
    if (photoPreview) URL.revokeObjectURL(photoPreview);
    setPhotoPreview(file ? URL.createObjectURL(file) : null);
    aiRequest.current += 1;
    autoAnalyzed.current = null;
    setAiLoading(false);
    undoAiFill.current.forEach((undo) => undo());
    forgetCapture();
    setBarcodeMatch(null);
    setStatusMsg(null);
  };

  const runAiCapture = async (files: File[], single = false) => {
    if (files.length === 0) return;
    const request = ++aiRequest.current;
    setAiLoading(true);
    setError(null);
    try {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      if (name.trim()) fd.append("hint", name.trim());
      if (single) fd.append("single", "true");
      const { provider, items } = await apiFetch<AiCaptureResponse>("/api/ai/capture", {
        method: "POST",
        body: fd,
      });
      if (request !== aiRequest.current) return;
      if (items.length === 0) {
        setStatusMsg("La IA no encontró objetos en la foto. Prueba con otra o llena la ficha a mano.");
        return;
      }
      if (items.length > 1) {
        setStatusMsg(null);
        setAiSimilar([]);
        setBarcodeMatch(null);
        setDetected({ items, files });
        return;
      }
      const res = items[0];
      const sug = res.suggestion;
      const filled: string[] = [];
      // Only empty fields are filled: what the user typed wins, including what they typed
      // while the request was running (the functional setter reads the latest value).
      const fill = (
        label: string,
        current: string,
        value: unknown,
        set: (update: (prev: string) => string) => void
      ) => {
        if (!current.trim() && value !== null && value !== undefined && String(value).trim()) {
          const written = String(value);
          set((prev) => (prev.trim() ? prev : written));
          undoAiFill.current.push(() => set((prev) => (prev === written ? "" : prev)));
          filled.push(label);
        }
      };
      fill("nombre", name, sug.name, setName);
      fill("marca", brand, sug.brand, setBrand);
      fill("modelo", model, sug.model, setModel);
      fill("n° de serie", serialNumber, sug.serial_number, setSerialNumber);
      fill("código", barcode, sug.barcode, setBarcode);
      fill("notas", notes, sug.notes, setNotes);
      fill("garantía", warrantyUntil, sug.warranty_until, setWarrantyUntil);
      fill("fecha de compra", purchaseDate, sug.purchase_date, setPurchaseDate);
      fill("precio", purchasePrice, sug.purchase_price, setPurchasePrice);
      if (sug.item_type && sug.item_type !== itemType) {
        const [before, written] = [itemType, sug.item_type];
        setItemType((prev) => (prev === before ? written : prev));
        undoAiFill.current.push(() => setItemType((prev) => (prev === written ? before : prev)));
        filled.push("tipo");
      }
      if (sug.unit && unit === "unid" && sug.unit !== "unid") {
        const written = sug.unit;
        setUnit((prev) => (prev === "unid" ? written : prev));
        undoAiFill.current.push(() => setUnit((prev) => (prev === written ? "unid" : prev)));
        filled.push("unidad");
      }
      if (sug.quantity && quantity === "1" && sug.quantity !== 1) {
        const written = String(sug.quantity);
        setQuantity((prev) => (prev === "1" ? written : prev));
        undoAiFill.current.push(() => setQuantity((prev) => (prev === written ? "1" : prev)));
        filled.push("cantidad");
      }
      if (sug.condition && sug.condition !== condition) {
        const [before, written] = [condition, sug.condition];
        setCondition((prev) => (prev === before ? written : prev));
        undoAiFill.current.push(() => setCondition((prev) => (prev === written ? before : prev)));
        filled.push("estado");
      }
      if (res.tag_ids.length > 0) {
        let added: number[] = [];
        setSelectedTags((prev) => {
          added = res.tag_ids.filter((id) => !prev.includes(id));
          return [...prev, ...added];
        });
        undoAiFill.current.push(() => setSelectedTags((prev) => prev.filter((id) => !added.includes(id))));
        filled.push("etiquetas");
      }
      setAiFilled(filled);
      setAiSimilar(res.similar_items);
      setAiCaptureId((n) => n + 1);
      if (res.barcode_matches.length > 0) {
        setBarcodeMatch(res.barcode_matches[0]);
      }
      setStatusMsg(
        filled.length > 0
          ? `IA (${provider}) rellenó: ${filled.join(", ")}. Revisa antes de guardar.`
          : "La IA no encontró datos nuevos en la foto."
      );
    } catch (err) {
      if (request !== aiRequest.current) return;
      setError(err instanceof ApiError ? err.message : "No se pudo analizar la foto");
    } finally {
      if (request === aiRequest.current) setAiLoading(false);
    }
  };

  const leaveReview = () => {
    setDetected(null);
    handlePhotoChange(null); // first: it undoes what an earlier capture filled in
    resetAi();
  };

  const handleManySaved = (count: number) => {
    onStatsChange?.();
    leaveReview();
    if (burstMode) {
      setBurstCount((c) => c + count);
      setStatusMsg(`${count} ítems listos. Toma la siguiente foto.`);
    } else {
      navigate(locationId ? `/locations/${locationId}` : "/");
    }
  };

  // Text fields the chat can change, as the form holds them (strings).
  const refineFields: Array<{
    label: string;
    key: keyof ItemSuggestion;
    value: string;
    set: (update: (prev: string) => string) => void;
  }> = [
    { label: "nombre", key: "name", value: name, set: setName },
    { label: "marca", key: "brand", value: brand, set: setBrand },
    { label: "modelo", key: "model", value: model, set: setModel },
    { label: "n° de serie", key: "serial_number", value: serialNumber, set: setSerialNumber },
    { label: "código", key: "barcode", value: barcode, set: setBarcode },
    { label: "notas", key: "notes", value: notes, set: setNotes },
    { label: "garantía", key: "warranty_until", value: warrantyUntil, set: setWarrantyUntil },
    { label: "fecha de compra", key: "purchase_date", value: purchaseDate, set: setPurchaseDate },
    { label: "precio", key: "purchase_price", value: purchasePrice, set: setPurchasePrice },
  ];

  const tagNames = (ids: number[]) =>
    tags.filter((t) => ids.includes(t.id)).map((t) => t.name).sort();

  // The form as it is now, so the model sees the user's own edits too.
  const formSnapshot = (): ItemSuggestion => ({
    name: name.trim() || null,
    brand: brand.trim() || null,
    model: model.trim() || null,
    serial_number: serialNumber.trim() || null,
    barcode: barcode.trim() || null,
    item_type: itemType,
    unit: unit || null,
    quantity: Number(quantity) || null,
    condition,
    purchase_date: purchaseDate || null,
    purchase_price: purchasePrice ? Number(purchasePrice) : null,
    warranty_until: warrantyUntil || null,
    notes: notes.trim() || null,
    suggested_tags: tagNames(selectedTags),
    confidence: null,
  });

  const refineWithAi = async (message: string, history: ChatTurn[]): Promise<string> => {
    const sent = formSnapshot();
    const request = aiRequest.current;
    const fd = new FormData();
    if (photoFile) fd.append("files", photoFile);
    extraFiles.forEach((f) => fd.append("files", f));
    fd.append("suggestion", JSON.stringify(sent));
    fd.append("message", message);
    fd.append("history", JSON.stringify(history));
    const res = await apiFetch<AiRefineResponse>("/api/ai/refine", { method: "POST", body: fd });
    if (request !== aiRequest.current) return res.reply; // the photo changed meanwhile
    const sug = res.suggestion;

    // Only what the model changed is applied; a field the user edited while the
    // request ran keeps the user's value (the setter compares with what was sent).
    const changed: string[] = [];
    for (const f of refineFields) {
      const before = f.value;
      const after = sug[f.key] === null || sug[f.key] === undefined ? "" : String(sug[f.key]);
      if (after.trim() !== before.trim()) {
        f.set((prev) => (prev === before ? after : prev));
        changed.push(f.label);
      }
    }
    if (sug.item_type && sug.item_type !== itemType) {
      setItemType(sug.item_type);
      changed.push("tipo");
    }
    if (sug.unit && sug.unit !== unit) {
      setUnit(sug.unit);
      changed.push("unidad");
    }
    if (sug.quantity && sug.quantity !== sent.quantity) {
      setQuantity(String(sug.quantity));
      changed.push("cantidad");
    }
    if (sug.condition && sug.condition !== condition) {
      setCondition(sug.condition);
      changed.push("estado");
    }
    if (tagNames(res.tag_ids).join("|") !== sent.suggested_tags.join("|")) {
      setSelectedTags(res.tag_ids);
      changed.push("etiquetas");
    }
    setAiFilled(changed);
    setAiSimilar(res.similar_items);
    if (res.barcode_matches.length > 0) setBarcodeMatch(res.barcode_matches[0]);
    setStatusMsg(changed.length > 0 ? `IA cambió: ${changed.join(", ")}.` : null);
    return res.reply;
  };

  const aiRing = (label: string) =>
    aiFilled.includes(label) ? " ring-2 ring-[#7C3AED]/50" : "";

  const handleBarcodeLookup = async (code: string) => {
    setBarcode(code);
    setShowScanner(false);
    setBarcodeMatch(null);
    setStatusMsg("Buscando código de barras...");
    try {
      const res = await apiFetch<{
        found: boolean;
        source: string | null;
        local_items: Item[];
        external: { name: string; brand: string | null } | null;
      }>(`/api/items/lookup/${encodeURIComponent(code)}`);

      if (res.local_items.length > 0) {
        setBarcodeMatch(res.local_items[0]);
        setStatusMsg(
          `Producto ya existe en inventario: ${res.local_items[0].name}`
        );
      } else if (res.external) {
        if (!name) setName(res.external.name);
        if (!brand && res.external.brand) setBrand(res.external.brand);
        setItemType("consumable");
        setStatusMsg(`Autocompletado desde ${res.source}`);
      } else {
        setStatusMsg("Código no encontrado en bases externas; ingrésalo manualmente.");
      }
    } catch {
      setStatusMsg(null);
    }
  };

  const handlePlusOneExisting = async () => {
    if (!barcodeMatch) return;
    await apiFetch(`/api/items/${barcodeMatch.id}/adjust-stock`, {
      method: "POST",
      body: JSON.stringify({ delta: 1, reason: "reposicion" }),
    });
    setStatusMsg(`+1 sumado a "${barcodeMatch.name}"`);
    setBarcodeMatch(null);
    setBarcode("");
    onStatsChange?.();
  };

  const handleReadNfcLocation = async () => {
    setScanningNfc(true);
    setStatusMsg("Acerca el teléfono al tag NFC de la caja...");
    const controller = new AbortController();
    try {
      await scanLocationNfcTag(async (shortCode) => {
        controller.abort();
        try {
          const loc = await apiFetch<LocationNode>(
            `/api/locations/code/${shortCode}`
          );
          setLocationId(String(loc.id));
          setStatusMsg(`Ubicación detectada: ${loc.full_path}`);
        } catch {
          setError("Tag NFC no corresponde a ninguna ubicación registrada.");
        } finally {
          setScanningNfc(false);
        }
      }, controller.signal);
    } catch (err) {
      setScanningNfc(false);
      setError(err instanceof Error ? err.message : "Error leyendo NFC");
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    aiRequest.current += 1; // an analysis still running is for an item being saved already
    setAiLoading(false);
    setError(null);
    setSaving(true);
    try {
      const created = await apiFetch<Item>("/api/items", {
        method: "POST",
        body: JSON.stringify({
          item_type: itemType,
          name,
          brand: brand || null,
          model: model || null,
          serial_number: serialNumber || null,
          barcode: barcode || null,
          location_id: locationId ? Number(locationId) : null,
          quantity: Number(quantity) || 1,
          unit: unit || "unid",
          min_quantity: minQuantity !== "" ? Number(minQuantity) : null,
          condition,
          warranty_until: warrantyUntil || null,
          purchase_date: purchaseDate || null,
          purchase_price: purchasePrice !== "" ? Number(purchasePrice) : null,
          notes: notes || null,
          tag_ids: selectedTags,
        }),
      });

      if (photoFile) {
        const fd = new FormData();
        fd.append("file", photoFile);
        await apiFetch(`/api/items/${created.id}/photo`, {
          method: "POST",
          body: fd,
        });
      }
      let photoNotice: string | null = null;
      if (catalogPhoto) {
        try {
          await apiFetch(`/api/items/${created.id}/photo-url`, {
            method: "POST",
            body: JSON.stringify({ url: catalogPhoto.url, keep_current: true }),
          });
        } catch (err) {
          // The item exists already: report it instead of failing the whole save.
          photoNotice = `No se pudo descargar la foto elegida (${
            err instanceof ApiError ? err.message : "error de red"
          }). Puedes elegir otra desde la ficha.`;
        }
      }

      onStatsChange?.();

      if (burstMode) {
        setBurstCount((c) => c + 1);
        setName("");
        setBrand("");
        setModel("");
        setSerialNumber("");
        setBarcode("");
        setQuantity("1");
        setNotes("");
        setPurchaseDate("");
        setPurchasePrice("");
        handlePhotoChange(null);
        resetAi();
        setCatalogPhoto(null);
        setStatusMsg(photoNotice ?? `Guardado "${created.name}". Listo para el siguiente.`);
      } else {
        navigate(`/items/${created.id}`, { state: photoNotice ? { notice: photoNotice } : undefined });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error al guardar");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-bold">Agregar ítem</h1>
        <button
          type="button"
          onClick={() => setBurstMode((b) => !b)}
          className={`px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1.5 border transition-colors ${
            burstMode
              ? "bg-[#D97706] text-white border-[#D97706]"
              : "bg-white dark:bg-[#1C2024] border-slate-200 dark:border-slate-800"
          }`}
        >
          <Zap className="w-3.5 h-3.5" />
          Modo Ráfaga {burstCount > 0 ? `(${burstCount})` : ""}
        </button>
      </div>

      {statusMsg && (
        <div className="p-3 rounded-xl bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-900 text-blue-700 dark:text-blue-300 text-xs flex items-center justify-between gap-2">
          <span>{statusMsg}</span>
          {barcodeMatch && (
            <button
              type="button"
              onClick={handlePlusOneExisting}
              className="px-2.5 py-1 rounded-lg bg-[#2563EB] text-white font-semibold shrink-0"
            >
              +1 al stock
            </button>
          )}
        </div>
      )}

      {aiSimilar.length > 0 && (
        <div className="p-3 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900 text-xs space-y-1.5">
          <div className="font-semibold text-amber-800 dark:text-amber-300">
            ¿Ya lo tienes? Ítems parecidos en el inventario:
          </div>
          {aiSimilar.map((it) => (
            <button
              key={it.id}
              type="button"
              onClick={() => navigate(`/items/${it.id}`)}
              className="block text-left text-amber-900 dark:text-amber-200 underline"
            >
              {it.name}
              {it.brand ? ` · ${it.brand}` : ""} ({it.quantity} {it.unit})
            </button>
          ))}
        </div>
      )}

      {error && (
        <div className="p-3 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 text-red-700 dark:text-red-300 text-xs">
          {error}
        </div>
      )}

      {detected && (
        <MultiItemReview
          items={detected.items}
          files={detected.files}
          tags={tags}
          locations={locations}
          locationId={locationId}
          onLocationChange={setLocationId}
          onSaved={handleManySaved}
          onSingle={() => {
            const { files } = detected;
            setDetected(null);
            void runAiCapture(files, true);
          }}
          onCancel={() => {
            onStatsChange?.();
            leaveReview();
          }}
        />
      )}

      {/* Hidden, not unmounted: "Es un solo objeto" comes back to it. */}
      <form
        onSubmit={handleSubmit}
        hidden={detected !== null}
        className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-4"
      >
        {/* Type selector */}
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={() => setItemType("asset")}
            className={`p-3 rounded-xl border text-left flex items-center gap-2.5 ${
              itemType === "asset"
                ? "border-[#D97706] bg-[#D97706]/10 text-[#D97706]"
                : "border-slate-200 dark:border-slate-800"
            }`}
          >
            <Wrench className="w-5 h-5 shrink-0" />
            <div>
              <div className="text-sm font-semibold">Herramienta / Activo</div>
              <div className="text-[11px] opacity-75">Prestable, con serie</div>
            </div>
          </button>
          <button
            type="button"
            onClick={() => setItemType("consumable")}
            className={`p-3 rounded-xl border text-left flex items-center gap-2.5 ${
              itemType === "consumable"
                ? "border-[#D97706] bg-[#D97706]/10 text-[#D97706]"
                : "border-slate-200 dark:border-slate-800"
            }`}
          >
            <Package className="w-5 h-5 shrink-0" />
            <div>
              <div className="text-sm font-semibold">Consumible</div>
              <div className="text-[11px] opacity-75">Con stock y compras</div>
            </div>
          </button>
        </div>

        {/* Location + NFC */}
        <div>
          <label className="block text-xs font-semibold text-slate-500 mb-1">
            Ubicación {burstMode ? "(fijada en Modo Ráfaga)" : ""}
          </label>
          <div className="flex gap-2">
            <select
              value={locationId}
              onChange={(e) => setLocationId(e.target.value)}
              className="flex-1 px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            >
              <option value="">Sin ubicación asignada</option>
              {locations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.full_path}
                </option>
              ))}
            </select>
            {isWebNfcSupported() && (
              <button
                type="button"
                onClick={handleReadNfcLocation}
                disabled={scanningNfc}
                className="px-3 py-2.5 rounded-xl bg-[#2563EB] text-white text-xs font-semibold flex items-center gap-1.5 shrink-0"
              >
                <Nfc className="w-4 h-4" />
                {scanningNfc ? "Leyendo..." : "Leer NFC"}
              </button>
            )}
            <button
              type="button"
              onClick={() => setShowLocationQrScanner(true)}
              className="px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold flex items-center gap-1.5 shrink-0"
              title="Escanear QR de ubicación"
            >
              <QrCode className="w-4 h-4 text-[#2563EB]" />
              QR
            </button>
          </div>
        </div>

        {/* Photo + Barcode row */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Foto principal
            </label>
            {catalogPhoto && (
              <div className="mb-2 flex items-center gap-2 p-1.5 rounded-xl border border-slate-200 dark:border-slate-700">
                {catalogPhoto.thumbnail ? (
                  <img src={catalogPhoto.thumbnail} alt="Foto elegida" className="w-14 h-14 rounded-lg object-contain bg-white" />
                ) : (
                  <ImageIcon className="w-6 h-6 m-4 text-slate-400" />
                )}
                <div className="flex-1 min-w-0 text-xs">
                  <div className="font-semibold">Foto elegida de la web</div>
                  <div className="text-slate-500 truncate">
                    {photoFile ? "Tu foto se guardará como adjunto." : catalogPhoto.url}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setCatalogPhoto(null)}
                  className="px-2 py-1 text-xs text-red-600"
                >
                  Quitar
                </button>
              </div>
            )}
            <label className="cursor-pointer flex items-center justify-center gap-2 h-24 rounded-xl border-2 border-dashed border-slate-300 dark:border-slate-700 hover:border-[#D97706] overflow-hidden">
              {photoPreview ? (
                <img
                  src={photoPreview}
                  alt="Preview"
                  className="w-full h-full object-cover"
                />
              ) : (
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <Camera className="w-5 h-5 text-[#D97706]" />
                  <span>Tomar o subir foto</span>
                </div>
              )}
              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = ""; // so the same photo can be chosen again
                  if (file) handlePhotoChange(file);
                }}
              />
            </label>
            <button
              type="button"
              onClick={() => setShowPhotoPicker(true)}
              className="mt-2 w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold flex items-center justify-center gap-1.5"
            >
              <ImageIcon className="w-4 h-4" />
              {catalogPhoto ? "Cambiar foto de la web" : "Buscar foto en la web o pegar URL"}
            </button>
            {showPhotoPicker && (
              <PhotoPicker
                initialQuery={[name, brand, model].filter((v) => v.trim()).join(" ")}
                barcode={barcode.trim() || undefined}
                onClose={() => setShowPhotoPicker(false)}
                onPick={async (url, thumbnail) => setCatalogPhoto({ url, thumbnail })}
              />
            )}
            {aiEnabled && (
              <div className="mt-2 space-y-1.5">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => photoFile && runAiCapture([photoFile, ...extraFiles])}
                    disabled={!photoFile || aiLoading}
                    className="flex-1 px-3 py-2 rounded-xl bg-[#7C3AED] text-white text-xs font-semibold flex items-center justify-center gap-1.5 disabled:opacity-50"
                  >
                    <Sparkles className="w-4 h-4" />
                    {aiLoading ? "Analizando..." : "Rellenar con IA"}
                  </button>
                  <label
                    className="cursor-pointer px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold flex items-center gap-1.5"
                    title="Agregar foto de la etiqueta, placa o boleta"
                  >
                    <Paperclip className="w-4 h-4" />
                    {extraFiles.length > 0 ? `+${extraFiles.length}` : "Etiqueta/boleta"}
                    <input
                      type="file"
                      accept="image/*,application/pdf"
                      multiple
                      className="hidden"
                      onChange={(e) => {
                        const picked = Array.from(e.target.files || []);
                        setExtraFiles((prev) => [...prev, ...picked].slice(0, 3));
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>
                {aiCaptureId > 0 && (
                  <AiRefineChat
                    key={aiCaptureId}
                    onSend={refineWithAi}
                    disabled={aiLoading}
                    placeholder="Ej.: la marca es Makita"
                  />
                )}
                {!photoFile && (
                  <p className="text-[11px] text-slate-500">{aiAuto
                      ? "La foto se analiza sola. Puede tener uno o varios objetos."
                      : "Toma una foto para usar la IA. Puede tener uno o varios objetos."}</p>
                )}
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Código de barras (EAN/UPC)
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={barcode}
                onChange={(e) => setBarcode(e.target.value)}
                placeholder="Escanear o escribir"
                className="flex-1 px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
              />
              <button
                type="button"
                onClick={() => setShowScanner(true)}
                className="px-3 py-2.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-sm flex items-center gap-1.5"
                title="Abrir escáner"
              >
                <Barcode className="w-4 h-4 text-[#D97706]" />
              </button>
            </div>
            {barcode && (
              <button
                type="button"
                onClick={() => handleBarcodeLookup(barcode)}
                className="mt-1.5 text-xs text-[#2563EB] font-medium"
              >
                Buscar información del código →
              </button>
            )}
          </div>
        </div>

        {/* Name, Brand, Model */}
        <div>
          <label className="block text-xs font-semibold text-slate-500 mb-1">
            Nombre *
          </label>
          <input
            type="text"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="ej. Taladro percutor, Pilas AA, Llave allen..."
            className={`w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm${aiRing("nombre")}`}
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Marca
            </label>
            <input
              type="text"
              value={brand}
              onChange={(e) => setBrand(e.target.value)}
              className={`w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm${aiRing("marca")}`}
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Modelo
            </label>
            <input
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className={`w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm${aiRing("modelo")}`}
            />
          </div>
        </div>

        {/* Quantity, Unit, Min Quantity */}
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Cantidad
            </label>
            <input
              type="number"
              step="any"
              min="0"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Unidad
            </label>
            <select
              value={unit}
              onChange={(e) => setUnit(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            >
              {["unid", "caja", "metro", "litro", "kg", "par", "set"].map(
                (u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                )
              )}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1">
              Stock mínimo
            </label>
            <input
              type="number"
              step="any"
              min="0"
              value={minQuantity}
              onChange={(e) => setMinQuantity(e.target.value)}
              placeholder="Opcional"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
          </div>
        </div>

        {/* Extra details */}
        {!burstMode && (
          <>
            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  Estado
                </label>
                <select
                  value={condition}
                  onChange={(e) => setCondition(e.target.value as ItemCondition)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
                >
                  <option value="nuevo">Nuevo</option>
                  <option value="bueno">Bueno</option>
                  <option value="usado">Usado</option>
                  <option value="reparar">Por reparar</option>
                  <option value="danado">Dañado</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  N° de serie
                </label>
                <input
                  type="text"
                  value={serialNumber}
                  onChange={(e) => setSerialNumber(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  Garantía hasta
                </label>
                <input
                  type="date"
                  value={warrantyUntil}
                  onChange={(e) => setWarrantyUntil(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  Fecha de compra
                </label>
                <input
                  type="date"
                  value={purchaseDate}
                  onChange={(e) => setPurchaseDate(e.target.value)}
                  className={`w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm${aiRing("fecha de compra")}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  Precio (CLP)
                </label>
                <input
                  type="number"
                  min="0"
                  step="1"
                  inputMode="numeric"
                  value={purchasePrice}
                  onChange={(e) => setPurchasePrice(e.target.value)}
                  className={`w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm${aiRing("precio")}`}
                />
              </div>
            </div>

            {tags.length > 0 && (
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  Etiquetas
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {tags.map((t) => {
                    const active = selectedTags.includes(t.id);
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() =>
                          setSelectedTags((prev) =>
                            active
                              ? prev.filter((x) => x !== t.id)
                              : [...prev, t.id]
                          )
                        }
                        className={`px-2.5 py-1 rounded-full text-xs font-medium border ${
                          active
                            ? "bg-[#D97706] text-white border-[#D97706]"
                            : "border-slate-200 dark:border-slate-700"
                        }`}
                      >
                        {t.name}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-500 mb-1">
                Notas
              </label>
              <textarea
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
              />
            </div>
          </>
        )}

        <button
          type="submit"
          disabled={saving}
          className="w-full py-3 rounded-xl bg-[#D97706] hover:bg-[#B45309] text-white font-semibold text-sm flex items-center justify-center gap-2 disabled:opacity-60"
        >
          {burstMode ? <Plus className="w-4 h-4" /> : <CheckCircle2 className="w-4 h-4" />}
          {saving
            ? "Guardando..."
            : burstMode
            ? "Guardar y seguir con el siguiente"
            : "Guardar ítem"}
        </button>
      </form>

      {showScanner && (
        <Suspense fallback={null}>
          <BarcodeScanner
            onDetected={handleBarcodeLookup}
            onClose={() => setShowScanner(false)}
          />
        </Suspense>
      )}

      {showLocationQrScanner && (
        <Suspense fallback={null}>
          <BarcodeScanner
            onDetected={async (raw) => {
              setShowLocationQrScanner(false);
              const code = extractLocationShortCode(raw);
              if (!code) {
                setError("El QR no corresponde a una ubicación válida.");
                return;
              }
              try {
                const loc = await apiFetch<LocationNode>(
                  `/api/locations/code/${code}`
                );
                setLocationId(String(loc.id));
                setStatusMsg(`Ubicación detectada por QR: ${loc.full_path}`);
              } catch {
                setError("QR no corresponde a ninguna ubicación registrada.");
              }
            }}
            onClose={() => setShowLocationQrScanner(false)}
          />
        </Suspense>
      )}
    </div>
  );
}
