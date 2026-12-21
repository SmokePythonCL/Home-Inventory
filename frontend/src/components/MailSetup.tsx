import { useEffect, useState } from "react";
import { Check, Copy, Mail, ShieldCheck, Trash2 } from "lucide-react";
import { MailStatus, SenderAction, SenderRule } from "../types";
import { apiFetch, ApiError } from "../utils/api";

export function formatDateTime(value: string | null): string {
  if (!value) return "nunca";
  const d = new Date(value.includes("T") ? value : `${value.replace(" ", "T")}Z`);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString("es-CL");
}

export function CopyAddress({ address }: { address: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(address);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard needs HTTPS or localhost; the address stays selectable as text.
    }
  };
  return (
    <span className="inline-flex items-center gap-1.5 max-w-full">
      <code className="text-xs break-all select-all">{address}</code>
      <button
        type="button"
        onClick={copy}
        aria-label="Copiar dirección"
        className="p-1 rounded-md hover:bg-slate-100 dark:hover:bg-slate-800 shrink-0"
      >
        {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
      </button>
    </span>
  );
}

/** Gmail sends a code to the new forwarding address; it has to be typed back in Gmail. */
export function GmailVerificationNotice({
  status,
  onDismissed,
}: {
  status: MailStatus;
  onDismissed: () => void;
}) {
  const v = status.gmail_verification;
  if (!v) return null;
  const dismiss = async () => {
    await apiFetch("/api/inbox/verification", { method: "DELETE" }).catch(() => {});
    onDismissed();
  };
  return (
    <div className="p-3 rounded-2xl border border-[#2563EB]/40 bg-blue-50 dark:bg-blue-950/30 text-sm space-y-2">
      <div className="font-semibold flex items-center gap-1.5">
        <ShieldCheck className="w-4 h-4 text-[#2563EB]" />
        Confirma el reenvío en Gmail
      </div>
      <p className="text-xs text-slate-600 dark:text-slate-300">
        Gmail envió un código a {status.address ?? "la dirección de compras"} (
        {formatDateTime(v.received_at)}). Escríbelo en Gmail → Configuración → Reenvío.
      </p>
      {v.code && <div className="text-2xl font-bold tracking-widest select-all">{v.code}</div>}
      <div className="flex flex-wrap gap-2">
        {v.url && (
          <a
            href={v.url}
            target="_blank"
            rel="noreferrer noopener"
            className="px-3 py-1.5 rounded-xl bg-[#2563EB] text-white text-xs font-semibold"
          >
            Abrir enlace de Google
          </a>
        )}
        <button
          type="button"
          onClick={dismiss}
          className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold"
        >
          Ya lo confirmé
        </button>
      </div>
    </div>
  );
}

const RULE_LABEL: Record<SenderAction, string> = { allow: "Siempre analizar", block: "Ignorar siempre" };

/** Mail settings card: address, retention and the learned sender rules. */
export function MailSettings({ isAdmin }: { isAdmin: boolean }) {
  const [status, setStatus] = useState<MailStatus | null>(null);
  const [rules, setRules] = useState<SenderRule[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    apiFetch<MailStatus>("/api/inbox/status").then(setStatus).catch(() => setStatus(null));
    apiFetch<SenderRule[]>("/api/inbox/senders").then(setRules).catch(() => setRules([]));
  };

  useEffect(() => {
    load();
  }, []);

  const change = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar");
    }
  };

  if (!status) return null;
  return (
    <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
      <div>
        <h2 className="font-bold text-sm flex items-center gap-1.5">
          <Mail className="w-4 h-4 text-[#D97706]" />
          Compras por correo
        </h2>
        {status.enabled ? (
          <div className="text-xs text-slate-500 space-y-0.5">
            <div>
              Reenvía tus compras a {status.address ? <CopyAddress address={status.address} /> : "la dirección de servicio"}
            </div>
            <div>
              Último correo: {formatDateTime(status.last_received_at)} · los correos ya revisados se
              borran a los {status.retention_days} días
            </div>
          </div>
        ) : (
          <p className="text-xs text-slate-500">
            No configurado: falta MAIL_WEBHOOK_SECRET en el servidor y el Worker de correo (ver
            docs/OPERACION.md).
          </p>
        )}
      </div>

      <GmailVerificationNotice status={status} onDismissed={load} />

      {status.enabled && (
        <div className="space-y-1.5">
          <h3 className="text-xs font-semibold">Remitentes</h3>
          {rules.length === 0 ? (
            <p className="text-xs text-slate-500">
              Aún no hay reglas. Se aprenden solas: importar una compra hace confiable a esa tienda, y
              tres correos descartados de un mismo remitente lo silencian.
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
              {rules.map((r) => (
                <li key={r.domain} className="py-2 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-medium truncate">{r.domain}</div>
                    <div className="text-xs text-slate-500">
                      {r.source === "auto" ? "Aprendida" : "Manual"} · {r.imported_count} importadas ·{" "}
                      {r.ignored_count} descartadas
                    </div>
                  </div>
                  {isAdmin ? (
                    <div className="flex items-center gap-1 shrink-0">
                      <select
                        value={r.action}
                        onChange={(e) =>
                          change(() =>
                            apiFetch(`/api/inbox/senders/${encodeURIComponent(r.domain)}`, {
                              method: "PUT",
                              body: JSON.stringify({ action: e.target.value }),
                            })
                          )
                        }
                        aria-label={`Regla para ${r.domain}`}
                        className="px-2 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
                      >
                        <option value="allow">{RULE_LABEL.allow}</option>
                        <option value="block">{RULE_LABEL.block}</option>
                      </select>
                      <button
                        type="button"
                        onClick={() =>
                          change(() =>
                            apiFetch(`/api/inbox/senders/${encodeURIComponent(r.domain)}`, { method: "DELETE" })
                          )
                        }
                        aria-label={`Olvidar ${r.domain}`}
                        className="p-1.5 rounded-lg text-slate-500 hover:text-red-600"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ) : (
                    <span className="text-xs text-slate-500 shrink-0">{RULE_LABEL[r.action]}</span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {error && <div className="text-xs text-red-600">{error}</div>}
    </div>
  );
}
