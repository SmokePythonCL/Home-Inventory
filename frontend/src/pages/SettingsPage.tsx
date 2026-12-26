import { FormEvent, useEffect, useState } from "react";
import {
  ArchiveRestore,
  Download,
  KeyRound,
  LogOut,
  Monitor,
  Moon,
  Sun,
  Tag as TagIcon,
  Trash2,
  Upload,
  UserPlus,
} from "lucide-react";
import { StatsResponse, Tag, User } from "../types";
import { apiFetch, ApiError } from "../utils/api";
import { McpConnections } from "../components/McpConnections";
import { AiSettings } from "../components/AiSettings";
import { MailSettings } from "../components/MailSetup";
import { TwoFactorSettings } from "../components/TwoFactorSettings";

interface SettingsPageProps {
  user: User;
  theme: "light" | "dark" | "system";
  onThemeChange: (t: "light" | "dark" | "system") => void;
  onLogout: () => void;
}

export function SettingsPage({
  user,
  theme,
  onThemeChange,
  onLogout,
}: SettingsPageProps) {
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [tags, setTags] = useState<Tag[]>([]);
  const [users, setUsers] = useState<User[]>([]);

  // Password change
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwMsg, setPwMsg] = useState<string | null>(null);

  // New tag
  const [newTagName, setNewTagName] = useState("");

  // New user (admin)
  const [newUsername, setNewUsername] = useState("");
  const [newDisplayName, setNewDisplayName] = useState("");
  const [newUserPass, setNewUserPass] = useState("");
  const [newUserRole, setNewUserRole] = useState<"member" | "admin">("member");

  const [backingUp, setBackingUp] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [restoreMsg, setRestoreMsg] = useState<string | null>(null);

  const load = async () => {
    apiFetch<StatsResponse>("/api/stats").then(setStats).catch(() => {});
    apiFetch<Tag[]>("/api/tags").then(setTags).catch(() => {});
    if (user.role === "admin") {
      apiFetch<User[]>("/api/users").then(setUsers).catch(() => {});
    }
  };

  useEffect(() => {
    load();
  }, [user.role]);

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault();
    setPwMsg(null);
    try {
      await apiFetch("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setPwMsg("Contraseña actualizada. Se cerraron tus otras sesiones y se desconectaron tus asistentes MCP.");
    } catch (err) {
      setPwMsg(err instanceof ApiError ? err.message : "Error al actualizar");
    }
  };

  const handleRunBackup = async () => {
    setBackingUp(true);
    try {
      await apiFetch("/api/backup/run", { method: "POST" });
      load();
    } finally {
      setBackingUp(false);
    }
  };

  const handleRestoreBackup = async (file: File | undefined) => {
    if (!file) return;
    if (
      !confirm(
        "¿Restaurar este respaldo .zip? Se reemplazarán la base de datos y los adjuntos actuales."
      )
    ) {
      return;
    }
    setRestoring(true);
    setRestoreMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiFetch<{
        items_count: number;
        restored_photos: number;
        restored_attachments: number;
      }>("/api/backup/restore", { method: "POST", body: fd });
      setRestoreMsg(
        `Respaldo restaurado: ${res.items_count} ítems, ${res.restored_photos} fotos y ${res.restored_attachments} adjuntos. Vuelve a iniciar sesión y revisa tu verificación en dos pasos: queda como estaba en el respaldo.`
      );
    } catch (err) {
      setRestoreMsg(
        err instanceof ApiError ? err.message : "Error al restaurar respaldo"
      );
    } finally {
      setRestoring(false);
    }
  };

  const handleCreateTag = async (e: FormEvent) => {
    e.preventDefault();
    if (!newTagName.trim()) return;
    await apiFetch("/api/tags", {
      method: "POST",
      body: JSON.stringify({ name: newTagName }),
    });
    setNewTagName("");
    load();
  };

  const handleDeleteTag = async (id: number) => {
    await apiFetch(`/api/tags/${id}`, { method: "DELETE" });
    load();
  };

  const handleCreateUser = async (e: FormEvent) => {
    e.preventDefault();
    await apiFetch("/api/users", {
      method: "POST",
      body: JSON.stringify({
        username: newUsername,
        display_name: newDisplayName,
        password: newUserPass,
        role: newUserRole,
      }),
    });
    setNewUsername("");
    setNewDisplayName("");
    setNewUserPass("");
    load();
  };

  const handleDeleteUser = async (id: number) => {
    if (!confirm("¿Eliminar este usuario?")) return;
    await apiFetch(`/api/users/${id}`, { method: "DELETE" });
    load();
  };

  return (
    <div className="max-w-3xl mx-auto space-y-5">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-bold">Ajustes y Respaldos</h1>
        <button
          type="button"
          onClick={onLogout}
          className="px-3 py-1.5 rounded-xl border border-red-200 dark:border-red-900 text-red-600 text-xs font-semibold flex items-center gap-1.5"
        >
          <LogOut className="w-4 h-4" />
          Cerrar sesión
        </button>
      </div>

      {/* Stats Summary */}
      {stats && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-center">
          <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3">
            <div className="text-xl font-bold text-[#D97706]">
              {stats.total_items}
            </div>
            <div className="text-xs text-slate-500">Ítems totales</div>
          </div>
          <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3">
            <div className="text-xl font-bold">{stats.locations_count}</div>
            <div className="text-xs text-slate-500">Ubicaciones</div>
          </div>
          <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3">
            <div className="text-xl font-bold text-amber-600">
              {stats.low_stock_count}
            </div>
            <div className="text-xs text-slate-500">Stock bajo</div>
          </div>
          <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3">
            <div className="text-xl font-bold text-[#2563EB]">
              {stats.active_loans_count}
            </div>
            <div className="text-xs text-slate-500">Prestados</div>
          </div>
        </div>
      )}

      {/* Theme */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-2.5">
        <h2 className="font-bold text-sm">Apariencia</h2>
        <div className="grid grid-cols-3 gap-2 text-xs">
          {(
            [
              { val: "light", label: "Claro", Icon: Sun },
              { val: "dark", label: "Oscuro", Icon: Moon },
              { val: "system", label: "Sistema", Icon: Monitor },
            ] as const
          ).map(({ val, label, Icon }) => (
            <button
              key={val}
              type="button"
              onClick={() => onThemeChange(val)}
              className={`py-2.5 rounded-xl border flex items-center justify-center gap-1.5 font-medium ${
                theme === val
                  ? "border-[#D97706] bg-[#D97706]/10 text-[#D97706]"
                  : "border-slate-200 dark:border-slate-700"
              }`}
            >
              <Icon className="w-4 h-4" />
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Weekly Backup (admin only: the zip contains the full database) */}
      {user.role === "admin" && (
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="min-w-0">
            <h2 className="font-bold text-sm">Respaldo semanal automático (.zip)</h2>
            <p className="text-xs text-slate-500">
              {stats?.backup.exists
                ? `Último respaldo: ${stats.backup.updated_at?.slice(0, 10)} (${(
                    stats.backup.size_bytes / 1024
                  ).toFixed(1)} KB)`
                : "Aún no se ha generado respaldo"}
            </p>
          </div>
          <div className="grid grid-cols-3 gap-2 sm:flex sm:shrink-0">
            <button
              type="button"
              onClick={handleRunBackup}
              disabled={backingUp}
              className="px-2 sm:px-3 py-2 rounded-xl bg-[#D97706] text-white text-xs font-semibold flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 text-center disabled:opacity-50"
            >
              <ArchiveRestore className="w-4 h-4" />
              {backingUp ? "Creando..." : "Respaldar ahora"}
            </button>
            <a
              href="/api/backup/download"
              className="px-2 sm:px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-semibold flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 text-center"
            >
              <Download className="w-4 h-4" />
              Descargar
            </a>
            {user.role === "admin" && (
              <label className="cursor-pointer px-2 sm:px-3 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 text-center">
                <Upload className="w-4 h-4" />
                {restoring ? "Restaurando..." : "Restaurar .zip"}
                <input
                  type="file"
                  accept=".zip,application/zip"
                  disabled={restoring}
                  className="hidden"
                  onChange={(e) => {
                    handleRestoreBackup(e.target.files?.[0]);
                    e.target.value = "";
                  }}
                />
              </label>
            )}
          </div>
        </div>
        {restoreMsg && (
          <div className="text-xs px-3 py-2 rounded-xl bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300">
            {restoreMsg}
          </div>
        )}
      </div>
      )}

      {user.role === "admin" && <AiSettings />}

      <MailSettings isAdmin={user.role === "admin"} />

      {user.role === "admin" && <McpConnections />}

      {/* Tags */}
      <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
        <h2 className="font-bold text-sm flex items-center gap-1.5">
          <TagIcon className="w-4 h-4 text-[#D97706]" />
          Etiquetas
        </h2>
        <form onSubmit={handleCreateTag} className="flex gap-2">
          <input
            type="text"
            value={newTagName}
            onChange={(e) => setNewTagName(e.target.value)}
            placeholder="Nueva etiqueta (ej. Electricidad, Jardín)"
            className="flex-1 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
          />
          <button
            type="submit"
            className="px-3.5 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold"
          >
            Crear
          </button>
        </form>
        <div className="flex flex-wrap gap-1.5">
          {tags.map((t) => (
            <span
              key={t.id}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-100 dark:bg-slate-800 text-xs"
            >
              {t.name}
              <button
                type="button"
                onClick={() => handleDeleteTag(t.id)}
                className="text-slate-400 hover:text-red-500"
              >
                ×
              </button>
            </span>
          ))}
        </div>
      </div>

      {/* Change Password */}
      <form
        onSubmit={handleChangePassword}
        className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3"
      >
        <h2 className="font-bold text-sm flex items-center gap-1.5">
          <KeyRound className="w-4 h-4 text-[#D97706]" />
          Cambiar mi contraseña
        </h2>
        {pwMsg && <div className="text-xs text-[#2563EB]">{pwMsg}</div>}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <input
            type="password"
            required
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            placeholder="Contraseña actual"
            className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
          />
          <input
            type="password"
            required
            minLength={10}
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            placeholder="Nueva contraseña (mín. 10)"
            className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
          />
        </div>
        <button
          type="submit"
          className="px-4 py-2 rounded-xl bg-[#14171A] dark:bg-[#D97706] text-white text-xs font-semibold"
        >
          Actualizar contraseña
        </button>
      </form>

      <TwoFactorSettings />

      {/* Admin: Users */}
      {user.role === "admin" && (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
          <h2 className="font-bold text-sm flex items-center gap-1.5">
            <UserPlus className="w-4 h-4 text-[#2563EB]" />
            Usuarios del hogar
          </h2>
          <form
            onSubmit={handleCreateUser}
            className="grid grid-cols-1 sm:grid-cols-4 gap-2"
          >
            <input
              type="text"
              required
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="Usuario"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
            />
            <input
              type="text"
              required
              value={newDisplayName}
              onChange={(e) => setNewDisplayName(e.target.value)}
              placeholder="Nombre"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
            />
            <input
              type="password"
              required
              minLength={10}
              value={newUserPass}
              onChange={(e) => setNewUserPass(e.target.value)}
              placeholder="Contraseña"
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
            />
            <div className="flex gap-2">
              <select
                value={newUserRole}
                onChange={(e) =>
                  setNewUserRole(e.target.value as "member" | "admin")
                }
                className="flex-1 px-2 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs"
              >
                <option value="member">Miembro</option>
                <option value="admin">Admin</option>
              </select>
              <button
                type="submit"
                className="px-3 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-semibold"
              >
                Crear
              </button>
            </div>
          </form>

          <div className="space-y-1.5">
            {users.map((u) => (
              <div
                key={u.id}
                className="flex items-center justify-between px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/50 text-xs"
              >
                <span>
                  <strong>{u.display_name}</strong> (@{u.username}) ·{" "}
                  <span className="uppercase text-[10px] text-[#D97706]">
                    {u.role}
                  </span>
                </span>
                {u.id !== user.id && (
                  <button
                    type="button"
                    onClick={() => handleDeleteUser(u.id)}
                    className="p-1 text-red-500"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
