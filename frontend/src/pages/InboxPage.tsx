import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FileText, Inbox, Mail } from "lucide-react";
import {
  ChatTurn,
  InboxLine,
  InboxRefineResponse,
  InboxPurchase,
  InboxStatus,
  LocationNode,
  MailStatus,
  SenderAction,
} from "../types";
import { apiFetch, ApiError } from "../utils/api";
import { AiRefineChat } from "../components/AiRefineChat";
import { CopyAddress, formatDateTime, GmailVerificationNotice } from "../components/MailSetup";

interface InboxPageProps {
  onStatsChange?: () => void;
}

type LineAction = "create" | "add" | "discard";

interface LineDraft {
  action: LineAction;
  quantity: string;
  locationId: string;
}

const TABS: Array<{ status: InboxStatus; label: string }> = [
  { status: "pending", label: "Por revisar" },
  { status: "error", label: "Con error" },
  { status: "imported", label: "Importadas" },
  { status: "ignored", label: "Ignoradas" },
];

function formatMoney(value: number | null, currency: string | null): string {
  if (value === null) return "";
  const code = currency || "CLP";
  try {
    return new Intl.NumberFormat("es-CL", {
      style: "currency",
      currency: code,
      maximumFractionDigits: code === "CLP" ? 0 : 2,
    }).format(value);
  } catch {
    return `${value} ${code}`;
  }
}

function defaultDraft(line: InboxLine): LineDraft {
  return {
    action: line.matched_item_id ? "add" : "create",
    quantity: String(line.quantity),
    locationId: "",
  };
}

function draftsFor(lines: InboxLine[]): Record<number, LineDraft> {
  return Object.fromEntries(lines.map((l) => [l.id, defaultDraft(l)]));
}

function PurchaseCard({
  purchase,
  locations,
  onChanged,
  onUpdated,
}: {
  purchase: InboxPurchase;
  locations: LocationNode[];
  onChanged: () => void;
  /** Replaces this purchase in place, so the card (and its chat) stays mounted. */
  onUpdated: (purchase: InboxPurchase) => void;
}) {
  const [drafts, setDrafts] = useState<Record<number, LineDraft>>(() => draftsFor(purchase.lines));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setDraft = (lineId: number, patch: Partial<LineDraft>) =>
    setDrafts((d) => ({ ...d, [lineId]: { ...d[lineId], ...patch } }));

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo completar la acción");
    } finally {
      setBusy(false);
    }
  };

  const pendingLines = purchase.lines.filter((l) => l.status === "pending");

  const handleImport = () =>
    run(() =>
      apiFetch(`/api/inbox/${purchase.id}/import`, {
        method: "POST",
        body: JSON.stringify({
          lines: pendingLines.map((l) => {
            const d = drafts[l.id] ?? defaultDraft(l);
            return {
              line_id: l.id,
              action: d.action,
              quantity: Number(d.quantity) > 0 ? Number(d.quantity) : null,
              location_id: d.locationId ? Number(d.locationId) : null,
            };
          }),
        }),
      })
    );

  // Refining replaces every line, so it is offered only while nothing was imported.
  const canRefine =
    purchase.status !== "imported" && purchase.lines.every((l) => l.status === "pending");

  const refine = async (message: string, history: ChatTurn[]): Promise<string> => {
    const res = await apiFetch<InboxRefineResponse>(`/api/inbox/${purchase.id}/refine`, {
      method: "POST",
      body: JSON.stringify({ message, history }),
    });
    setDrafts(draftsFor(res.purchase.lines));
    onUpdated(res.purchase);
    return res.reply;
  };

  const received = purchase.purchase_date || purchase.received_at?.slice(0, 10);
  // Offer the rule that would change what happens next time: trust what was set aside, silence the rest.
  const nextRule: SenderAction = purchase.status === "ignored" ? "allow" : "block";

  return (
    <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold text-sm truncate">
            {purchase.merchant || purchase.original_sender || purchase.sender || "Remitente desconocido"}
          </div>
          {purchase.merchant && purchase.original_sender && (
            <div className="text-xs text-slate-500 truncate">{purchase.original_sender}</div>
          )}
          <div className="text-xs text-slate-500 truncate">{purchase.subject}</div>
          <div className="text-xs text-slate-500">
            {received}
            {purchase.order_id ? ` · Pedido ${purchase.order_id}` : ""}
          </div>
        </div>
        <div className="text-sm font-bold shrink-0">
          {formatMoney(purchase.total, purchase.currency)}
        </div>
      </div>

      {purchase.files.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {purchase.files.map((f) => (
            <a
              key={f.id}
              href={`/api/media/attachments/${f.file_path}`}
              target="_blank"
              rel="noreferrer"
              className="text-xs flex items-center gap-1 px-2 py-1 rounded-lg bg-slate-100 dark:bg-slate-800"
            >
              <FileText className="w-3.5 h-3.5" />
              {f.filename}
            </a>
          ))}
        </div>
      )}

      {purchase.filter_reason && purchase.status === "ignored" && (
        <div className="text-xs px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
          {purchase.filter_reason}
        </div>
      )}

      {purchase.error && (
        <div className="text-xs px-3 py-2 rounded-xl bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300">
          {purchase.error}
        </div>
      )}

      {purchase.lines.length > 0 && (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {purchase.lines.map((line) => {
            const d = drafts[line.id] ?? defaultDraft(line);
            const done = line.status !== "pending";
            return (
              <li key={line.id} className="py-2.5 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-medium">
                      {line.name}
                      {line.brand ? (
                        <span className="text-slate-500 font-normal"> · {line.brand}</span>
                      ) : null}
                    </div>
                    <div className="text-xs text-slate-500">
                      {line.quantity} {line.unit || "unid"}
                      {line.unit_price !== null
                        ? ` · ${formatMoney(line.unit_price, purchase.currency)} c/u`
                        : ""}
                    </div>
                  </div>
                  {done && (
                    <span className="text-xs text-slate-500 shrink-0">
                      {line.status === "created" && "Creado"}
                      {line.status === "added" && "Stock sumado"}
                      {line.status === "discarded" && "Descartado"}
                      {line.result_item_id && (
                        <>
                          {" · "}
                          <Link to={`/items/${line.result_item_id}`} className="text-[#2563EB]">
                            ver
                          </Link>
                        </>
                      )}
                    </span>
                  )}
                </div>

                {!done && purchase.status === "pending" && (
                  <div className="flex flex-wrap gap-2">
                    <select
                      value={d.action}
                      onChange={(e) => setDraft(line.id, { action: e.target.value as LineAction })}
                      aria-label={`Acción para ${line.name}`}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
                    >
                      <option value="create">Crear ítem nuevo</option>
                      {line.matched_item_id && (
                        <option value="add">
                          Sumar a «{line.matched_item_name}» ({line.matched_item_quantity}{" "}
                          {line.matched_item_unit})
                        </option>
                      )}
                      <option value="discard">Descartar</option>
                    </select>
                    {d.action !== "discard" && (
                      <input
                        type="number"
                        min="0"
                        step="any"
                        value={d.quantity}
                        onChange={(e) => setDraft(line.id, { quantity: e.target.value })}
                        aria-label={`Cantidad de ${line.name}`}
                        className="w-20 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
                      />
                    )}
                    {d.action === "create" && (
                      <select
                        value={d.locationId}
                        onChange={(e) => setDraft(line.id, { locationId: e.target.value })}
                        aria-label={`Ubicación de ${line.name}`}
                        className="flex-1 min-w-40 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
                      >
                        <option value="">Sin ubicación</option>
                        {locations.map((loc) => (
                          <option key={loc.id} value={loc.id}>
                            {loc.full_path}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {error && <div className="text-xs text-red-600">{error}</div>}

      {canRefine && (
        <AiRefineChat
          onSend={refine}
          disabled={busy}
          placeholder="Ej.: las pilas no venían"
        />
      )}

      <div className="flex flex-wrap gap-2 justify-end">
        {purchase.status === "pending" && pendingLines.length > 0 && (
          <button
            type="button"
            disabled={busy}
            onClick={handleImport}
            className="px-3 py-2 rounded-xl bg-[#D97706] text-white text-xs font-semibold disabled:opacity-50"
          >
            Importar al inventario
          </button>
        )}
        {(purchase.status === "error" || purchase.status === "ignored") && (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(() => apiFetch(`/api/inbox/${purchase.id}/retry`, { method: "POST" }))}
            className="px-3 py-2 rounded-xl bg-[#7C3AED] text-white text-xs font-semibold disabled:opacity-50"
          >
            {busy ? "Analizando..." : purchase.status === "ignored" ? "Analizar igual" : "Volver a analizar"}
          </button>
        )}
        {purchase.sender_domain && purchase.sender_rule !== nextRule && (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              run(() =>
                apiFetch(`/api/inbox/senders/${encodeURIComponent(purchase.sender_domain!)}`, {
                  method: "PUT",
                  body: JSON.stringify({ action: nextRule }),
                })
              )
            }
            className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold"
          >
            {nextRule === "block"
              ? `Ignorar siempre ${purchase.sender_domain}`
              : `Confiar en ${purchase.sender_domain}`}
          </button>
        )}
        {purchase.status !== "ignored" && purchase.status !== "imported" && (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(() => apiFetch(`/api/inbox/${purchase.id}/ignore`, { method: "POST" }))}
            className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold"
          >
            No es una compra
          </button>
        )}
      </div>
    </div>
  );
}

export function InboxPage({ onStatsChange }: InboxPageProps) {
  const [tab, setTab] = useState<InboxStatus>("pending");
  const [purchases, setPurchases] = useState<InboxPurchase[]>([]);
  const [status, setStatus] = useState<MailStatus | null>(null);
  const [locations, setLocations] = useState<LocationNode[]>([]);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, st] = await Promise.all([
        apiFetch<InboxPurchase[]>(`/api/inbox?status=${tab}`),
        apiFetch<MailStatus>("/api/inbox/status"),
      ]);
      setPurchases(list);
      setStatus(st);
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : "No se pudo cargar la bandeja");
    } finally {
      setLoading(false);
    }
  }, [tab]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    apiFetch<LocationNode[]>("/api/locations").then(setLocations).catch(() => {});
  }, []);

  const changed = () => {
    load();
    onStatsChange?.();
  };

  const updated = (purchase: InboxPurchase) => {
    setPurchases((list) => list.map((p) => (p.id === purchase.id ? purchase : p)));
    onStatsChange?.();
  };

  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold flex items-center gap-2">
            <Inbox className="w-5 h-5 text-[#D97706]" />
            Compras por correo
          </h1>
          {status && (
            <p className="text-xs text-slate-500">
              {status.enabled ? (
                <>
                  Reenvía tus compras a{" "}
                  {status.address ? <CopyAddress address={status.address} /> : "la dirección de servicio"} ·
                  último correo {formatDateTime(status.last_received_at)}
                </>
              ) : (
                "Correo no configurado"
              )}
            </p>
          )}
        </div>
      </div>

      {status && <GmailVerificationNotice status={status} onDismissed={load} />}

      {status && !status.enabled && (
        <div className="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#1C2024] text-sm space-y-1">
          <div className="font-semibold flex items-center gap-2">
            <Mail className="w-4 h-4" />
            Conecta tu correo
          </div>
          <p className="text-xs text-slate-500">
            Despliega el Worker de <code>mail-worker/</code>, define MAIL_WEBHOOK_SECRET y MAIL_ADDRESS en
            el .env del servidor y crea en Gmail un filtro que reenvíe tus compras a esa dirección. Ver
            docs/OPERACION.md.
          </p>
        </div>
      )}

      {status?.last_error && (
        <div className="text-xs px-3 py-2 rounded-xl bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300">
          {status.last_error}
        </div>
      )}
      {status?.enabled && !status.ai_enabled && (
        <div className="text-xs px-3 py-2 rounded-xl bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300">
          Sin modelo de IA configurado: los correos quedarán con error hasta definir GEMINI_API_KEY.
        </div>
      )}
      {message && (
        <div className="text-xs px-3 py-2 rounded-xl bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300">
          {message}
        </div>
      )}

      <div className="flex gap-1.5 overflow-x-auto" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.status}
            type="button"
            role="tab"
            aria-selected={tab === t.status}
            onClick={() => setTab(t.status)}
            className={`px-3 py-1.5 rounded-xl text-xs font-semibold border shrink-0 ${
              tab === t.status
                ? "bg-[#D97706] text-white border-[#D97706]"
                : "border-slate-200 dark:border-slate-700"
            }`}
          >
            {t.label}
            {t.status === "pending" && status && status.pending_count > 0
              ? ` (${status.pending_count})`
              : ""}
          </button>
        ))}
      </div>

      {loading ? (
        <p className="py-8 text-center text-sm text-slate-500">Cargando...</p>
      ) : purchases.length === 0 ? (
        <p className="py-8 text-center text-sm text-slate-500">
          {tab === "pending" ? "No hay compras por revisar." : "No hay correos en esta lista."}
        </p>
      ) : (
        <div className="space-y-3">
          {purchases.map((p) => (
            <PurchaseCard
              key={p.id}
              purchase={p}
              locations={locations}
              onChanged={changed}
              onUpdated={updated}
            />
          ))}
        </div>
      )}
    </div>
  );
}
