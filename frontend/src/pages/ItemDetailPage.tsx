import { FormEvent, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Camera,
  Edit3,
  FileText,
  Handshake,
  ImageIcon,
  MapPin,
  Minus,
  Package,
  Paperclip,
  Plus,
  Trash2,
  Wrench,
} from "lucide-react";
import { Item, ItemCondition, LocationNode } from "../types";
import { apiFetch, ApiError } from "../utils/api";
import { PhotoPicker } from "../components/PhotoPicker";
import { StockAdjustSheet, StockReason } from "../components/StockAdjustSheet";

interface ItemDetailPageProps {
  onStatsChange?: () => void;
}

export function ItemDetailPage({ onStatsChange }: ItemDetailPageProps) {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const notice = (useLocation().state as { notice?: string } | null)?.notice;

  const [item, setItem] = useState<Item | null>(null);
  const [locations, setLocations] = useState<LocationNode[]>([]);
  const [editing, setEditing] = useState(false);
  const [showLoanModal, setShowLoanModal] = useState(false);
  const [showPhotoPicker, setShowPhotoPicker] = useState(false);
  const [showStockSheet, setShowStockSheet] = useState(false);

  // Edit state
  const [editName, setEditName] = useState("");
  const [editBrand, setEditBrand] = useState("");
  const [editModel, setEditModel] = useState("");
  const [editLocId, setEditLocId] = useState("");
  const [editMinQty, setEditMinQty] = useState("");
  const [editCondition, setEditCondition] = useState<ItemCondition>("bueno");
  const [editNotes, setEditNotes] = useState("");

  // Loan state
  const [borrowerName, setBorrowerName] = useState("");
  const [borrowerContact, setBorrowerContact] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [loanError, setLoanError] = useState<string | null>(null);

  // Attachment state
  const [attKind, setAttKind] = useState<"receipt" | "warranty" | "manual" | "photo">("receipt");

  const load = async () => {
    const data = await apiFetch<Item>(`/api/items/${id}`);
    setItem(data);
    setEditName(data.name);
    setEditBrand(data.brand || "");
    setEditModel(data.model || "");
    setEditLocId(data.location_id ? String(data.location_id) : "");
    setEditMinQty(data.min_quantity !== null ? String(data.min_quantity) : "");
    setEditCondition(data.condition);
    setEditNotes(data.notes || "");
  };

  useEffect(() => {
    load();
    apiFetch<LocationNode[]>("/api/locations").then(setLocations).catch(() => {});
  }, [id]);

  const adjustStock = async (delta: number, reason?: StockReason) => {
    if (!item) return;
    await apiFetch(`/api/items/${item.id}/adjust-stock`, {
      method: "POST",
      body: JSON.stringify({
        delta,
        reason: reason ?? (delta > 0 ? "reposicion" : "uso"),
      }),
    });
    load();
    onStatsChange?.();
  };

  const handlePhotoFromUrl = async (url: string, _thumb: string | null, keepCurrent: boolean) => {
    if (!item) return;
    await apiFetch(`/api/items/${item.id}/photo-url`, {
      method: "POST",
      body: JSON.stringify({ url, keep_current: keepCurrent }),
    });
    load();
  };

  const handlePhotoUpload = async (file: File | undefined) => {
    if (!file || !item) return;
    const fd = new FormData();
    fd.append("file", file);
    await apiFetch(`/api/items/${item.id}/photo`, { method: "POST", body: fd });
    load();
  };

  const handleAttachmentUpload = async (file: File | undefined) => {
    if (!file || !item) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("kind", attKind);
    await apiFetch(`/api/items/${item.id}/attachments`, {
      method: "POST",
      body: fd,
    });
    load();
  };

  const handleDeleteAttachment = async (attId: number) => {
    if (!item) return;
    await apiFetch(`/api/items/${item.id}/attachments/${attId}`, {
      method: "DELETE",
    });
    load();
  };

  const handleSaveEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!item) return;
    await apiFetch(`/api/items/${item.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        name: editName,
        brand: editBrand || null,
        model: editModel || null,
        location_id: editLocId ? Number(editLocId) : null,
        clear_location: !editLocId,
        min_quantity: editMinQty !== "" ? Number(editMinQty) : null,
        clear_min_quantity: editMinQty === "",
        condition: editCondition,
        notes: editNotes || null,
      }),
    });
    setEditing(false);
    load();
    onStatsChange?.();
  };

  const handleCreateLoan = async (e: FormEvent) => {
    e.preventDefault();
    if (!item) return;
    setLoanError(null);
    try {
      await apiFetch("/api/loans", {
        method: "POST",
        body: JSON.stringify({
          item_id: item.id,
          borrower_name: borrowerName,
          borrower_contact: borrowerContact || null,
          due_date: dueDate || null,
        }),
      });
      setShowLoanModal(false);
      setBorrowerName("");
      setBorrowerContact("");
      setDueDate("");
      load();
      onStatsChange?.();
    } catch (err) {
      setLoanError(
        err instanceof ApiError ? err.message : "No se pudo registrar préstamo"
      );
    }
  };

  const handleDeleteItem = async () => {
    if (!item) return;
    if (!confirm(`¿Eliminar "${item.name}"?`)) return;
    await apiFetch(`/api/items/${item.id}`, { method: "DELETE" });
    onStatsChange?.();
    navigate("/");
  };

  if (!item) {
    return (
      <div className="py-12 text-center text-sm text-slate-500">
        Cargando ítem...
      </div>
    );
  }

  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => navigate(-1)}
          className="inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-900 dark:hover:text-white"
        >
          <ArrowLeft className="w-4 h-4" />
          Volver
        </button>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setEditing((v) => !v)}
            className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-medium flex items-center gap-1.5"
          >
            <Edit3 className="w-3.5 h-3.5" />
            Editar
          </button>
          <button
            type="button"
            onClick={handleDeleteItem}
            className="p-2 rounded-xl text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {notice && (
        <div className="text-xs px-3 py-2 rounded-xl bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300">
          {notice}
        </div>
      )}

      {/* Main Card */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 flex flex-col sm:flex-row gap-4">
        <div className="relative w-full sm:w-44 h-44 rounded-xl bg-slate-100 dark:bg-slate-800 overflow-hidden shrink-0 flex items-center justify-center">
          {item.photo_path ? (
            <img
              src={`/api/media/photos/${item.photo_path}`}
              alt={item.name}
              className="w-full h-full object-cover"
            />
          ) : item.item_type === "asset" ? (
            <Wrench className="w-10 h-10 text-slate-400" />
          ) : (
            <Package className="w-10 h-10 text-slate-400" />
          )}
          <button
            type="button"
            onClick={() => setShowPhotoPicker(true)}
            aria-label="Buscar foto o usar una URL"
            title="Buscar foto o usar una URL"
            className="absolute bottom-2 right-12 p-2 rounded-xl bg-black/70 text-white hover:bg-black"
          >
            <ImageIcon className="w-4 h-4" />
          </button>
          <label
            className="cursor-pointer absolute bottom-2 right-2 p-2 rounded-xl bg-black/70 text-white hover:bg-black"
            aria-label="Tomar foto"
          >
            <Camera className="w-4 h-4" />
            <input
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => handlePhotoUpload(e.target.files?.[0])}
            />
          </label>
        </div>

        <div className="flex-1 space-y-2">
          <div className="flex items-start justify-between gap-2">
            <div>
              <span className="text-[11px] font-semibold uppercase tracking-wide text-[#D97706]">
                {item.item_type === "asset" ? "Herramienta / Activo" : "Consumible"}
              </span>
              <h1 className="text-xl font-bold">{item.name}</h1>
              {(item.brand || item.model) && (
                <p className="text-sm text-slate-500">
                  {[item.brand, item.model].filter(Boolean).join(" · ")}
                </p>
              )}
            </div>
          </div>

          {item.location_path && item.location_id && (
            <Link
              to={`/locations/${item.location_id}`}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[#2563EB] hover:underline"
            >
              <MapPin className="w-3.5 h-3.5" />
              {item.location_path}
            </Link>
          )}

          {/* Stock Controls */}
          <div className="pt-2 flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-1.5 bg-slate-100 dark:bg-slate-800 rounded-xl p-1">
              <button
                type="button"
                onClick={() => adjustStock(-1)}
                className="w-8 h-8 rounded-lg bg-white dark:bg-[#1C2024] flex items-center justify-center shadow-xs"
              >
                <Minus className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() => setShowStockSheet(true)}
                className="px-3 py-1 text-sm font-bold rounded-lg hover:bg-white/70 dark:hover:bg-[#1C2024] underline decoration-dotted underline-offset-4"
                title="Registrar uso, reposición o conteo"
              >
                {item.quantity} {item.unit}
              </button>
              <button
                type="button"
                onClick={() => adjustStock(1)}
                className="w-8 h-8 rounded-lg bg-[#D97706] text-white flex items-center justify-center"
              >
                <Plus className="w-4 h-4" />
              </button>
            </div>

            {item.item_type === "asset" && !item.is_loaned && (
              <button
                type="button"
                onClick={() => setShowLoanModal(true)}
                className="px-3.5 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold flex items-center gap-1.5"
              >
                <Handshake className="w-4 h-4" />
                Prestar herramienta
              </button>
            )}

            {item.is_loaned && (
              <span className="px-3 py-1.5 rounded-xl bg-blue-500/15 text-blue-700 dark:text-blue-300 text-xs font-semibold">
                Prestado a {item.active_loan?.borrower_name}
              </span>
            )}
          </div>

          {item.notes && (
            <p className="text-xs text-slate-600 dark:text-slate-300 pt-1">
              {item.notes}
            </p>
          )}
        </div>
      </div>

      {/* Inline Edit Form */}
      {editing && (
        <form
          onSubmit={handleSaveEdit}
          className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3"
        >
          <h2 className="font-bold text-sm">Editar información</h2>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <input
              type="text"
              required
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              placeholder="Nombre"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
            <input
              type="text"
              value={editBrand}
              onChange={(e) => setEditBrand(e.target.value)}
              placeholder="Marca"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
            <input
              type="text"
              value={editModel}
              onChange={(e) => setEditModel(e.target.value)}
              placeholder="Modelo"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <select
              value={editLocId}
              onChange={(e) => setEditLocId(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            >
              <option value="">Sin ubicación</option>
              {locations.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.full_path}
                </option>
              ))}
            </select>
            <input
              type="number"
              step="any"
              value={editMinQty}
              onChange={(e) => setEditMinQty(e.target.value)}
              placeholder="Stock mínimo"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
            <select
              value={editCondition}
              onChange={(e) => setEditCondition(e.target.value as ItemCondition)}
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            >
              <option value="nuevo">Nuevo</option>
              <option value="bueno">Bueno</option>
              <option value="usado">Usado</option>
              <option value="reparar">Por reparar</option>
              <option value="danado">Dañado</option>
            </select>
          </div>
          <textarea
            rows={2}
            value={editNotes}
            onChange={(e) => setEditNotes(e.target.value)}
            placeholder="Notas"
            className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 text-xs"
            >
              Cancelar
            </button>
            <button
              type="submit"
              className="px-4 py-1.5 rounded-xl bg-[#D97706] text-white text-xs font-semibold"
            >
              Guardar cambios
            </button>
          </div>
        </form>
      )}

      {/* Warranty & Attachments */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-bold text-sm">Garantía y Adjuntos</h2>
            {item.warranty_until && (
              <p className="text-xs text-slate-500">
                Garantía vigente hasta: {item.warranty_until}
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            <select
              value={attKind}
              onChange={(e) =>
                setAttKind(e.target.value as "receipt" | "warranty" | "manual" | "photo")
              }
              className="px-2.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-transparent text-xs"
            >
              <option value="receipt">Boleta</option>
              <option value="warranty">Garantía</option>
              <option value="manual">Manual PDF</option>
              <option value="photo">Foto extra</option>
            </select>
            <label className="cursor-pointer px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-semibold inline-flex items-center gap-1.5">
              <Paperclip className="w-3.5 h-3.5" />
              Subir archivo
              <input
                type="file"
                accept="image/*,application/pdf"
                className="hidden"
                onChange={(e) => handleAttachmentUpload(e.target.files?.[0])}
              />
            </label>
          </div>
        </div>

        {(item.attachments?.length || 0) === 0 ? (
          <p className="text-xs text-slate-400">
            No hay boletas, garantías ni manuales adjuntos.
          </p>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {item.attachments!.map((att) => (
              <div
                key={att.id}
                className="flex items-center justify-between gap-2 p-2.5 rounded-xl border border-slate-200 dark:border-slate-800 text-xs"
              >
                <a
                  href={`/api/media/attachments/${att.file_path}`}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center gap-2 min-w-0 text-[#2563EB] hover:underline"
                >
                  {att.mime_type.startsWith("image/") ? (
                    <img
                      src={`/api/media/attachments/${att.file_path}`}
                      alt=""
                      className="w-10 h-10 rounded-lg object-cover shrink-0"
                    />
                  ) : (
                    <FileText className="w-4 h-4 shrink-0" />
                  )}
                  <span className="truncate">
                    [{att.kind}] {att.filename}
                  </span>
                </a>
                <button
                  type="button"
                  onClick={() => handleDeleteAttachment(att.id)}
                  className="p-1 text-red-500"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Stock Movement History */}
      {(item.stock_movements?.length || 0) > 0 && (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-2">
          <h2 className="font-bold text-sm">Historial de stock</h2>
          <div className="space-y-1.5 text-xs">
            {item.stock_movements!.slice(0, 10).map((m) => (
              <div
                key={m.id}
                className="flex items-center justify-between text-slate-500"
              >
                <span>
                  <strong
                    className={
                      m.delta >= 0 ? "text-emerald-600" : "text-amber-600"
                    }
                  >
                    {m.delta >= 0 ? `+${m.delta}` : m.delta}
                  </strong>{" "}
                  ({m.reason}) {m.user_name ? `· ${m.user_name}` : ""}
                </span>
                <span>{m.created_at.slice(0, 10)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Loan Modal */}
      {showLoanModal && (
        <div
          className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4"
          onClick={() => setShowLoanModal(false)}
        >
          <form
            onSubmit={handleCreateLoan}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-sm bg-white dark:bg-[#1C2024] rounded-2xl p-5 space-y-3 border border-slate-200 dark:border-slate-800"
          >
            <h2 className="font-bold text-base">Prestar "{item.name}"</h2>
            {loanError && (
              <div className="text-xs text-red-600">{loanError}</div>
            )}
            <input
              type="text"
              required
              value={borrowerName}
              onChange={(e) => setBorrowerName(e.target.value)}
              placeholder="¿A quién se presta?"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
            <input
              type="text"
              value={borrowerContact}
              onChange={(e) => setBorrowerContact(e.target.value)}
              placeholder="Teléfono / contacto (opcional)"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            />
            <div>
              <label className="block text-xs text-slate-500 mb-1">
                Fecha límite de devolución
              </label>
              <input
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowLoanModal(false)}
                className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs"
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold"
              >
                Registrar préstamo
              </button>
            </div>
          </form>
        </div>
      )}
      {showPhotoPicker && (
        <PhotoPicker
          initialQuery={[item.name, item.brand, item.model].filter(Boolean).join(" ")}
          barcode={item.barcode || undefined}
          hasCurrentPhoto={Boolean(item.photo_path)}
          onClose={() => setShowPhotoPicker(false)}
          onPick={handlePhotoFromUrl}
        />
      )}
      {showStockSheet && (
        <StockAdjustSheet
          name={item.name}
          quantity={item.quantity}
          unit={item.unit}
          onClose={() => setShowStockSheet(false)}
          onConfirm={(delta, reason) => adjustStock(delta, reason)}
        />
      )}
    </div>
  );
}
