import { FormEvent, useState } from "react";
import { User } from "../types";
import { apiFetch, ApiError } from "../utils/api";

interface LoginPageProps {
  needsSetup: boolean;
  onAuthenticated: (user: User) => void;
}

export function LoginPage({ needsSetup, onAuthenticated }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const endpoint = needsSetup ? "/api/auth/setup" : "/api/auth/login";
      const body = needsSetup
        ? { username, display_name: displayName || username, password }
        : { username, password };
      const res = await apiFetch<{ user: User }>(endpoint, {
        method: "POST",
        body: JSON.stringify(body),
      });
      onAuthenticated(res.user);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Error de autenticación"
      );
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
              {needsSetup
                ? "Configura la cuenta administradora inicial"
                : "Inicia sesión para continuar"}
            </p>
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 text-red-700 dark:text-red-300 text-sm">
            {error}
          </div>
        )}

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
              minLength={6}
              autoComplete={needsSetup ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Mínimo 6 caracteres"
              className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 rounded-xl bg-[#D97706] hover:bg-[#B45309] text-white font-semibold text-sm disabled:opacity-60 transition-colors"
          >
            {loading
              ? "Procesando..."
              : needsSetup
              ? "Crear administrador"
              : "Entrar"}
          </button>
        </form>
      </div>
    </div>
  );
}
