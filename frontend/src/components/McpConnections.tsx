import { useEffect, useState } from "react";
import { Plug, Trash2 } from "lucide-react";
import { apiFetch, ApiError } from "../utils/api";

interface Connection {
  id: number;
  client_name: string;
  username: string;
  display_name: string;
  scope: string;
  created_at: string;
  last_used_at: string | null;
}

function formatDate(value: string | null): string {
  if (!value) return "nunca";
  const d = new Date(value.includes("T") ? value : `${value.replace(" ", "T")}Z`);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString("es-CL");
}

export function McpConnections() {
  const [connections, setConnections] = useState<Connection[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    apiFetch<Connection[]>("/api/oauth/connections")
      .then(setConnections)
      .catch(() => setConnections([]));

  useEffect(() => {
    load();
  }, []);

  const revoke = async (c: Connection) => {
    if (!confirm(`¿Revocar el acceso de ${c.client_name}? Tendrá que autorizarse de nuevo.`)) return;
    setError(null);
    try {
      await apiFetch(`/api/oauth/connections/${c.id}`, { method: "DELETE" });
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo revocar");
    }
  };

  const mcpUrl = `${window.location.origin}/api/mcp`;

  return (
    <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
      <div>
        <h2 className="font-bold text-sm flex items-center gap-1.5">
          <Plug className="w-4 h-4 text-[#D97706]" />
          Conexiones MCP
        </h2>
        <p className="text-xs text-slate-500">
          Asistentes (Claude, Gemini) autorizados a usar el inventario. La URL pública del servidor
          es la de PUBLIC_URL seguida de <code>/api/mcp</code>
          {window.location.protocol === "https:" ? (
            <>
              {" "}(aquí: <code className="break-all">{mcpUrl}</code>)
            </>
          ) : null}
          .
        </p>
      </div>
      {error && <div className="text-xs text-red-600">{error}</div>}
      {connections.length === 0 ? (
        <p className="text-xs text-slate-500">No hay conexiones activas.</p>
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {connections.map((c) => (
            <li key={c.id} className="py-2 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-sm font-medium truncate">{c.client_name}</div>
                <div className="text-xs text-slate-500">
                  {c.display_name} ·{" "}
                  {c.scope.includes("inventory:write") ? "lectura y escritura" : "solo lectura"} ·
                  último uso {formatDate(c.last_used_at)}
                </div>
              </div>
              <button
                type="button"
                onClick={() => revoke(c)}
                aria-label={`Revocar ${c.client_name}`}
                className="p-2 rounded-lg text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30 shrink-0"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
