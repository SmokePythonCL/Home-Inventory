import { FormEvent, useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { User } from "../types";
import { apiFetch, ApiError } from "../utils/api";
import { CopyButton } from "./CopyButton";
import { QRCodeSvg } from "./QRCodeSvg";

type Step =
  | { name: "idle" }
  | { name: "password" }
  | { name: "confirm"; secret: string; uri: string }
  | { name: "codes"; codes: string[] }
  | { name: "disable" };

const INPUT =
  "w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm";
const PRIMARY = "px-3 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold disabled:opacity-50";
const SECONDARY =
  "px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-semibold disabled:opacity-50";

/** Second factor and open sessions of the signed-in user. */
export function TwoFactorSettings() {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [step, setStep] = useState<Step>({ name: "idle" });
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ user: User }>("/api/auth/me")
      .then((res) => setEnabled(Boolean(res.user.totp_enabled)))
      .catch(() => {});
  }, []);

  const go = (next: Step) => {
    setStep(next);
    setPassword("");
    setCode("");
    setError(null);
  };

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo completar");
    } finally {
      setBusy(false);
    }
  };

  const post = <T,>(path: string, body?: object) =>
    apiFetch<T>(`/api/auth/${path}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      if (step.name === "password") {
        const res = await post<{ secret: string; uri: string }>("totp/setup", { password });
        go({ name: "confirm", ...res });
      } else if (step.name === "confirm") {
        const res = await post<{ recovery_codes: string[] }>("totp/enable", { secret: step.secret, code });
        setEnabled(true);
        go({ name: "codes", codes: res.recovery_codes });
      } else if (step.name === "disable") {
        await post("totp/disable", { password, code });
        setEnabled(false);
        go({ name: "idle" });
        setNotice("Verificación en dos pasos desactivada.");
      }
    });
  };

  const closeSessions = () =>
    run(async () => {
      await post("logout-all");
      setNotice("Se cerraron tus sesiones en los demás dispositivos.");
    });

  const passwordField = (
    <label className="block text-xs">
      Tu contraseña
      <input
        type="password"
        required
        autoFocus
        autoComplete="current-password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        className={INPUT}
      />
    </label>
  );
  const codeField = (label: string, onlyDigits = false) => (
    <label className="block text-xs">
      {label}
      <input
        type="text"
        required
        maxLength={20}
        autoFocus={onlyDigits}
        inputMode={onlyDigits ? "numeric" : "text"}
        autoCapitalize="off"
        autoCorrect="off"
        spellCheck={false}
        autoComplete="one-time-code"
        value={code}
        onChange={(e) => setCode(e.target.value)}
        className={INPUT}
      />
    </label>
  );
  const buttons = (label: string) => (
    <div className="flex gap-2">
      <button type="submit" disabled={busy} className={PRIMARY}>
        {label}
      </button>
      <button type="button" disabled={busy} onClick={() => go({ name: "idle" })} className={SECONDARY}>
        Cancelar
      </button>
    </div>
  );

  if (enabled === null) return null;
  return (
    <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
      <div>
        <h2 className="font-bold text-sm flex items-center gap-1.5">
          <ShieldCheck className="w-4 h-4 text-[#D97706]" />
          Seguridad de tu cuenta
        </h2>
        <p className="text-xs text-slate-500">
          Verificación en dos pasos: <strong>{enabled ? "activada" : "desactivada"}</strong>.{" "}
          {!enabled && "Pide un código de tu teléfono además de la contraseña."}
        </p>
      </div>

      {step.name === "idle" && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setNotice(null);
              go({ name: enabled ? "disable" : "password" });
            }}
            className={enabled ? SECONDARY : PRIMARY}
          >
            {enabled ? "Desactivar dos pasos" : "Activar dos pasos"}
          </button>
          <button type="button" disabled={busy} onClick={closeSessions} className={SECONDARY}>
            Cerrar mis otras sesiones
          </button>
        </div>
      )}

      {step.name === "password" && (
        <form onSubmit={submit} className="space-y-3 max-w-xs">
          {passwordField}
          {buttons("Continuar")}
        </form>
      )}

      {step.name === "confirm" && (
        <form onSubmit={submit} className="space-y-3 max-w-xs">
          <p className="text-xs text-slate-500">
            Escanea el QR con tu app de autenticación (Google Authenticator, Aegis, 1Password…) y escribe el
            código que muestra.
          </p>
          <QRCodeSvg value={step.uri} size={180} alt="QR para la app de autenticación" />
          <p className="text-xs text-slate-500">
            ¿Estás en el mismo teléfono? <a href={step.uri} className="text-[#2563EB] underline">Abrir en la app</a>{" "}
            o copia la clave: <code className="break-all select-all">{step.secret}</code>{" "}
            <CopyButton text={step.secret} label="Copiar clave" />
          </p>
          {codeField("Código de 6 dígitos", true)}
          {buttons("Activar")}
        </form>
      )}

      {step.name === "codes" && (
        <div className="space-y-3">
          <p className="text-xs">
            Guarda estos códigos de recuperación fuera del teléfono. Cada uno sirve una vez, por si pierdes la
            app. <strong>No se volverán a mostrar.</strong>
          </p>
          <ul className="grid grid-cols-2 gap-x-4 gap-y-1 max-w-xs p-3 rounded-xl bg-slate-100 dark:bg-slate-800 text-sm font-mono">
            {step.codes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
          <div className="flex gap-2">
            <CopyButton text={step.codes.join("\n")} label="Copiar códigos" className={SECONDARY} />
            <button type="button" onClick={() => go({ name: "idle" })} className={PRIMARY}>
              Ya los guardé
            </button>
          </div>
        </div>
      )}

      {step.name === "disable" && (
        <form onSubmit={submit} className="space-y-3 max-w-xs">
          {passwordField}
          {codeField("Código de la app o de recuperación")}
          {buttons("Desactivar")}
        </form>
      )}

      {error && (
        <div role="alert" className="text-xs text-red-600 dark:text-red-400">
          {error}
        </div>
      )}
      {notice && <div role="status" className="text-xs text-emerald-700 dark:text-emerald-400">{notice}</div>}
    </div>
  );
}
