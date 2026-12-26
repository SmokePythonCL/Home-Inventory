import { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { AiSettingsResponse } from "../types";
import { apiFetch, ApiError } from "../utils/api";

/** Which model reads photos and emails, and when it runs. Administrators only. */
export function AiSettings() {
  const [settings, setSettings] = useState<AiSettingsResponse | null>(null);
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState<"model" | "auto" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<AiSettingsResponse>("/api/ai/settings")
      .then((s) => {
        setSettings(s);
        setError(s.models_error);
        setChoice(s.model ?? "");
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "No se pudo cargar"));
  }, []);

  const save = async (body: { model: string | null } | { auto_capture: boolean }) => {
    setBusy("model" in body ? "model" : "auto");
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{
        model: string | null;
        auto_capture: boolean;
        test: { model: string; seconds: number } | null;
      }>("/api/ai/settings", { method: "PUT", body: JSON.stringify(body) });
      setSettings((s) => s && { ...s, model: res.model, auto_capture: res.auto_capture });
      if (res.test) setNotice(`${res.test.model} funciona: respondió la prueba en ${res.test.seconds} s.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar");
    } finally {
      setBusy(null);
    }
  };

  const unconfigured = settings && !settings.enabled;
  // A model Google no longer lists still has to show up as the current choice.
  const missing = settings?.model && !settings.models.some((m) => m.id === settings.model) ? settings.model : null;

  return (
    <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
      <div>
        <h2 className="font-bold text-sm flex items-center gap-1.5">
          <Sparkles className="w-4 h-4 text-[#7C3AED]" />
          Inteligencia artificial
        </h2>
        <p className="text-xs text-slate-500">
          {unconfigured
            ? "Sin configurar: define GEMINI_API_KEY o LOCAL_VLM_BASE_URL en el servidor."
            : "El modelo que lee las fotos y los correos de compra. Los modelos más grandes aciertan más, pero tardan y cuestan más."}
        </p>
      </div>

      {!settings && !error && <p className="text-xs text-slate-500">Consultando los modelos disponibles...</p>}
      {settings && !unconfigured && (
        <>
          <div className="flex flex-col sm:flex-row gap-2">
            <select
              value={choice}
              onChange={(e) => setChoice(e.target.value)}
              disabled={busy !== null}
              aria-label="Modelo de IA"
              className="flex-1 min-w-0 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm"
            >
              <option value="">
                Predeterminado del servidor{settings.default_model ? ` (${settings.default_model})` : ""}
              </option>
              {missing && <option value={missing}>{missing.replace("gemini:", "")} (ya no disponible)</option>}
              {settings.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy !== null || choice === (settings.model ?? "")}
              onClick={() => save({ model: choice || null })}
              className="px-3 py-2 rounded-xl bg-[#7C3AED] text-white text-xs font-semibold disabled:opacity-50"
            >
              {busy === "model" ? "Probando..." : "Probar y guardar"}
            </button>
          </div>
          <label className="flex items-start gap-2 text-xs">
            <input
              type="checkbox"
              checked={settings.auto_capture}
              disabled={busy !== null}
              onChange={(e) => save({ auto_capture: e.target.checked })}
              className="mt-0.5"
            />
            <span>
              Analizar al elegir la foto
              <span className="block text-slate-500">
                Al agregar un ítem, la IA lee la foto sin tocar ningún botón. Cada foto usa una consulta.
              </span>
            </span>
          </label>
        </>
      )}
      {error && (
        <div role="alert" className="text-xs text-red-600 dark:text-red-400 break-words">
          {error}
        </div>
      )}
      {notice && <div role="status" className="text-xs text-emerald-700 dark:text-emerald-400">{notice}</div>}
    </div>
  );
}
