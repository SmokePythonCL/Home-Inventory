import { FormEvent, lazy, Suspense, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Box,
  ChevronDown,
  ChevronRight,
  FolderPlus,
  Home,
  Layers,
  Plus,
  QrCode,
} from "lucide-react";
import { LocationKind, LocationNode } from "../types";
import { apiFetch } from "../utils/api";
import { extractLocationShortCode } from "../utils/nfc";

const BarcodeScanner = lazy(() =>
  import("../components/BarcodeScanner").then((m) => ({
    default: m.BarcodeScanner,
  }))
);

const KIND_LABELS: Record<LocationKind, string> = {
  room: "Habitación / Zona",
  furniture: "Mueble",
  shelf: "Estante",
  drawer: "Cajón",
  box: "Caja / Contenedor",
  other: "Otro",
};

export function LocationsPage() {
  const navigate = useNavigate();
  const [tree, setTree] = useState<LocationNode[]>([]);
  const [flat, setFlat] = useState<LocationNode[]>([]);
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [showModal, setShowModal] = useState(false);
  const [showQrScanner, setShowQrScanner] = useState(false);

  const [name, setName] = useState("");
  const [kind, setKind] = useState<LocationKind>("room");
  const [parentId, setParentId] = useState<string>("");
  const [description, setDescription] = useState("");

  const load = async () => {
    const [t, f] = await Promise.all([
      apiFetch<LocationNode[]>("/api/locations/tree"),
      apiFetch<LocationNode[]>("/api/locations"),
    ]);
    setTree(t);
    setFlat(f);
  };

  useEffect(() => {
    load();
  }, []);

  const toggle = (id: number) => {
    setExpanded((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const openCreate = (pid?: number) => {
    setParentId(pid ? String(pid) : "");
    setKind(pid ? "box" : "room");
    setName("");
    setDescription("");
    setShowModal(true);
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    await apiFetch("/api/locations", {
      method: "POST",
      body: JSON.stringify({
        name,
        kind,
        parent_id: parentId ? Number(parentId) : null,
        description: description || null,
      }),
    });
    setShowModal(false);
    if (parentId) {
      setExpanded((prev) => ({ ...prev, [Number(parentId)]: true }));
    }
    load();
  };

  const renderNode = (node: LocationNode, depth = 0) => {
    const hasChildren = (node.children?.length || 0) > 0;
    const isOpen = !!expanded[node.id];

    return (
      <div key={node.id} className="space-y-1">
        <div
          className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-xl px-3 py-2.5 flex items-center gap-2"
          style={{ marginLeft: `${Math.min(depth * 16, 64)}px` }}
        >
          <button
            type="button"
            onClick={() => hasChildren && toggle(node.id)}
            className={`p-1 rounded ${
              hasChildren ? "text-slate-600 dark:text-slate-300" : "opacity-20"
            }`}
            aria-label="Expandir"
          >
            {isOpen ? (
              <ChevronDown className="w-4 h-4" />
            ) : (
              <ChevronRight className="w-4 h-4" />
            )}
          </button>

          {node.kind === "room" ? (
            <Home className="w-4 h-4 text-[#D97706] shrink-0" />
          ) : node.kind === "box" ? (
            <Box className="w-4 h-4 text-[#2563EB] shrink-0" />
          ) : (
            <Layers className="w-4 h-4 text-slate-500 shrink-0" />
          )}

          <Link
            to={`/locations/${node.id}`}
            className="flex-1 min-w-0 font-medium text-sm truncate hover:text-[#D97706]"
          >
            {node.name}
            <span className="ml-2 text-[11px] text-slate-400">
              {KIND_LABELS[node.kind]}
            </span>
          </Link>

          <span className="px-2 py-0.5 rounded-full text-xs bg-slate-100 dark:bg-slate-800 font-semibold">
            {node.total_item_count}
          </span>

          <button
            type="button"
            onClick={() => openCreate(node.id)}
            className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-[#D97706]"
            title="Agregar sub-ubicación"
          >
            <Plus className="w-4 h-4" />
          </button>
        </div>

        {hasChildren &&
          isOpen &&
          node.children!.map((child) => renderNode(child, depth + 1))}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold">Ubicaciones</h1>
          <p className="text-xs text-slate-500">
            Árbol jerárquico con códigos NFC y QR
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowQrScanner(true)}
            className="px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#1C2024] text-sm font-semibold flex items-center gap-1.5"
          >
            <QrCode className="w-4 h-4 text-[#2563EB]" />
            Escanear QR
          </button>
          <button
            type="button"
            onClick={() => openCreate()}
            className="px-3.5 py-2 rounded-xl bg-[#D97706] text-white text-sm font-semibold flex items-center gap-1.5"
          >
            <FolderPlus className="w-4 h-4" />
            Nueva ubicación
          </button>
        </div>
      </div>

      {showQrScanner && (
        <Suspense fallback={null}>
          <BarcodeScanner
            onDetected={(raw) => {
              setShowQrScanner(false);
              const code = extractLocationShortCode(raw);
              if (code) navigate(`/l/${code}`);
            }}
            onClose={() => setShowQrScanner(false)}
          />
        </Suspense>
      )}

      {tree.length === 0 ? (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-8 text-center text-sm text-slate-500">
          Crea tu primera habitación o bodega para organizar tus cosas.
        </div>
      ) : (
        <div className="space-y-1.5">{tree.map((n) => renderNode(n))}</div>
      )}

      {showModal && (
        <div
          className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4"
          onClick={() => setShowModal(false)}
        >
          <form
            onSubmit={handleCreate}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md bg-white dark:bg-[#1C2024] rounded-2xl p-5 space-y-3.5 border border-slate-200 dark:border-slate-800"
          >
            <h2 className="font-bold text-base">Nueva ubicación</h2>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Nombre</label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="ej. Caja roja de herramientas"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-500 mb-1">Tipo</label>
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value as LocationKind)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
                >
                  {Object.entries(KIND_LABELS).map(([k, lbl]) => (
                    <option key={k} value={k}>
                      {lbl}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs text-slate-500 mb-1">
                  Dentro de
                </label>
                <select
                  value={parentId}
                  onChange={(e) => setParentId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
                >
                  <option value="">(Raíz)</option>
                  {flat.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.full_path}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs text-slate-500 mb-1">
                Descripción (opcional)
              </label>
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-sm"
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-xl bg-[#D97706] text-white text-sm font-semibold"
              >
                Guardar
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
