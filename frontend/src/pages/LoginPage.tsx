import { FormEvent, useState } from "react";
import { User } from "../types";
import { apiFetch, ApiError } from "../utils/api";
import { TurnstileWidget } from "../components/TurnstileWidget";

const MIN_NEW_PASSWORD = 10;

interface LoginPageProps {
  needsSetup: boolean;
  /** Set when this login comes from the internet and must solve the captcha. */
  captchaSiteKey: string | null;
  /** The server asked for a captcha this page did not show. */
  onCaptchaMissing: () => void;
  onAuthenticated: (user: User) => void;
}

export function LoginPage({ needsSetup, captchaSiteKey, onCaptchaMissing, onAuthenticated }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [captchaRound, setCaptchaRound] = useState(0);
  // Set after a correct password on an account with a second factor.
  const [challenge, setChallenge] = useState<string | null>(null);
  const [code, setCode] = useState("");

  const captcha = needsSetup ? null : captchaSiteKey;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (needsSetup) {
        const res = await apiFetch<{ user: User }>("/api/auth/setup", {
          method: "POST",
          body: JSON.stringify({ username, display_name: displayName || username, password }),
        });
        onAuthenticated(res.user);
        return;
      }
      const res = await apiFetch<{ user: User } | { needs_totp: true; challenge: string }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password, captcha_token: captchaToken }),
      });
      if ("needs_totp" in res) {
        setChallenge(res.challenge);
        setPassword("");
      } else {
        onAuthenticated(res.user);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error de autenticación");
      if (!captcha && err instanceof ApiError && err.status === 400) onCaptchaMissing();
    } finally {
      // Each captcha token works once, whatever the outcome.
      setCaptchaToken(null);
      setCaptchaRound((n) => n + 1);
      setLoading(false);
    }
  };

  const backToPassword = () => {
    setChallenge(null);
    setCode("");
  };

  const handleCode = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await apiFetch<{ user: User }>("/api/auth/login/totp", {
        method: "POST",
        body: JSON.stringify({ challenge, code }),
      });
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error de autenticación");
      setCode("");
      if (err instanceof ApiError && err.status === 410) backToPassword();
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F7F8FA] dark:bg-[#14171A] px-4">
      <div className="w-full max-w-sm bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm space-y-5">
        <div className="flex items-center gap-3">
          <img
            src="/icons/icon-192.png"
            alt="Inventario del Hogar"
            className="w-12 h-12 rounded-xl"
          />
          <div>
            <h1 className="text-lg font-bold">Inventario del Hogar</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {challenge
                ? "Verificación en dos pasos"
                : needsSetup
                ? "Configura la cuenta administradora inicial"
                : "Inicia sesión para continuar"}
            </p>
          </div>
        </div>

        {error && (
          <div role="alert" className="p-3 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 text-red-700 dark:text-red-300 text-sm">
            {error}
          </div>
        )}

        {challenge ? (
          <form onSubmit={handleCode} className="space-y-3.5">
            <div>
              <label
                htmlFor="totp-code"
                className="block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1"
              >
                Código
              </label>
              <input
                id="totp-code"
                type="text"
                required
                autoFocus
                maxLength={20}
                autoCapitalize="off"
                autoCorrect="off"
                spellCheck={false}
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="123456"
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              />
              <p className="mt-1 text-xs text-slate-500">
                El de tu app de autenticación, o uno de recuperación.
              </p>
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-xl bg-[#D97706] hover:bg-[#B45309] text-white font-semibold text-sm disabled:opacity-60 transition-colors"
            >
              {loading ? "Verificando..." : "Verificar"}
            </button>
            <button
              type="button"
              onClick={() => {
                backToPassword();
                setError(null);
              }}
              className="w-full text-xs text-slate-500 underline">
              Usar otra cuenta
            </button>
          </form>
        ) : (
        <form onSubmit={handleSubmit} className="space-y-3.5">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">
              Usuario
            </label>
            <input
              type="text"
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="ej. admin"
              className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
            />
          </div>

          {needsSetup && (
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">
                Nombre visible
              </label>
              <input
                type="text"
                required
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="ej. Administrador"
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">
              Contraseña
            </label>
            <input
              type="password"
              required
              minLength={needsSetup ? MIN_NEW_PASSWORD : undefined}
              autoComplete={needsSetup ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={needsSetup ? `Mínimo ${MIN_NEW_PASSWORD} caracteres` : undefined}
              className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
            />
          </div>

          {captcha && <TurnstileWidget key={captchaRound} siteKey={captcha} onToken={setCaptchaToken} />}

          <button
            type="submit"
            disabled={loading || (captcha !== null && !captchaToken)}
            className="w-full py-2.5 rounded-xl bg-[#D97706] hover:bg-[#B45309] text-white font-semibold text-sm disabled:opacity-60 transition-colors"
          >
            {loading
              ? "Procesando..."
              : needsSetup
              ? "Crear administrador"
              : "Entrar"}
          </button>
        </form>
        )}
      </div>
    </div>
  );
}
