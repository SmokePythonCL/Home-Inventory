import { useState } from "react";
import { Download, FileSpreadsheet, Upload } from "lucide-react";
import { apiFetch } from "../utils/api";

interface PreviewRow {
  item_type: string;
  name: string;
  brand: string | null;
  location: string | null;
  quantity: number;
  unit: string;
}

export function ImportExportPage() {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<{
    total: number;
    skipped: number;
    preview: PreviewRow[];
  } | null>(null);
  const [resultMsg, setResultMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleFileSelect = async (selected: File | null) => {
    setFile(selected);
    setResultMsg(null);
    if (!selected) {
      setPreview(null);
      return;
    }
    const fd = new FormData();
    fd.append("file", selected);
    const res = await apiFetch<{
      total: number;
      skipped: number;
      preview: PreviewRow[];
    }>("/api/import/preview", { method: "POST", body: fd });
    setPreview(res);
  };

  const handleCommit = async () => {
    if (!file) return;
    setLoading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiFetch<{ imported: number; skipped: number }>(
        "/api/import/commit",
        { method: "POST", body: fd }
      );
      setResultMsg(
        `Importación completada: ${res.imported} ítems importados (${res.skipped} omitidos).`
      );
      setPreview(null);
      setFile(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-3xl mx-auto space-y-5">
      <div>
        <h1 className="text-lg font-bold">Importar / Exportar Excel & CSV</h1>
        <p className="text-xs text-slate-500">
          Soporta ubicaciones jerárquicas separadas por{" "}
          <code>&gt;</code> (ej. <code>Bodega &gt; Estante 1 &gt; Caja Roja</code>)
        </p>
      </div>

      {/* Export */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
        <h2 className="font-bold text-sm">Exportar inventario completo</h2>
        <div className="flex flex-wrap gap-2">
          <a
            href="/api/export/xlsx"
            className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Download className="w-4 h-4" />
            Excel (.xlsx)
          </a>
          <a
            href="/api/export/csv"
            className="px-4 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Download className="w-4 h-4" />
            CSV (.csv)
          </a>
          <a
            href="/api/export/json"
            className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Download className="w-4 h-4" />
            JSON (.json)
          </a>
        </div>
      </div>

      {/* Import */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-4">
        <h2 className="font-bold text-sm">Importar desde .xlsx o .csv</h2>
        <label className="cursor-pointer flex flex-col items-center justify-center gap-2 py-8 rounded-xl border-2 border-dashed border-slate-300 dark:border-slate-700 hover:border-[#D97706]">
          <FileSpreadsheet className="w-8 h-8 text-[#D97706]" />
          <span className="text-xs text-slate-500">
            {file ? file.name : "Seleccionar archivo .xlsx o .csv"}
          </span>
          <input
            type="file"
            accept=".xlsx,.csv"
            className="hidden"
            onChange={(e) => handleFileSelect(e.target.files?.[0] || null)}
          />
        </label>

        {resultMsg && (
          <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 text-xs font-medium">
            {resultMsg}
          </div>
        )}

        {preview && (
          <div className="space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span>
                Detectados <strong>{preview.total}</strong> ítems válidos (
                {preview.skipped} omitidos)
              </span>
              <button
                type="button"
                disabled={loading || preview.total === 0}
                onClick={handleCommit}
                className="px-4 py-2 rounded-xl bg-[#D97706] text-white font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <Upload className="w-4 h-4" />
                {loading ? "Importando..." : "Confirmar importación"}
              </button>
            </div>

            <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-xl">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 dark:bg-slate-800/60">
                  <tr>
                    <th className="p-2">Nombre</th>
                    <th className="p-2">Tipo</th>
                    <th className="p-2">Marca</th>
                    <th className="p-2">Ubicación</th>
                    <th className="p-2">Cant.</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.preview.map((r, idx) => (
                    <tr
                      key={idx}
                      className="border-t border-slate-100 dark:border-slate-800"
                    >
                      <td className="p-2 font-medium">{r.name}</td>
                      <td className="p-2">{r.item_type}</td>
                      <td className="p-2">{r.brand || "—"}</td>
                      <td className="p-2">{r.location || "—"}</td>
                      <td className="p-2">
                        {r.quantity} {r.unit}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
