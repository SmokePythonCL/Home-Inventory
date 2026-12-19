import { ReactNode, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import {
  Archive,
  FolderTree,
  Handshake,
  Inbox,
  LogOut,
  Menu,
  PackagePlus,
  Settings,
  ShoppingCart,
  FileSpreadsheet,
  X,
} from "lucide-react";
import { User } from "../types";
import { GlobalSearch } from "./GlobalSearch";

interface LayoutProps {
  user: User;
  lowStockCount: number;
  inboxPendingCount: number;
  onLogout: () => void;
  children: ReactNode;
}

export function Layout({
  user,
  lowStockCount,
  inboxPendingCount,
  onLogout,
  children,
}: LayoutProps) {
  const [moreOpen, setMoreOpen] = useState(false);
  const navigate = useNavigate();

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `flex flex-col items-center justify-center gap-0.5 text-[11px] font-medium py-1.5 px-2 rounded-lg transition-colors ${
      isActive
        ? "text-[#D97706]"
        : "text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
    }`;

  return (
    <div className="min-h-screen flex flex-col bg-[#F7F8FA] dark:bg-[#14171A] text-[#14171A] dark:text-[#F7F8FA]">
      {/* Top Bar */}
      <header className="no-print sticky top-0 z-30 bg-white/95 dark:bg-[#1C2024]/95 backdrop-blur border-b border-slate-200 dark:border-slate-800 px-4 h-14 flex items-center justify-between">
        <button
          type="button"
          onClick={() => navigate("/")}
          className="flex items-center gap-2.5 text-left"
        >
          <img
            src="/icons/icon-192.png"
            alt="Inventario"
            className="w-8 h-8 rounded-lg"
          />
          <div>
            <div className="font-bold text-sm leading-tight tracking-tight">
              Inventario del Hogar
            </div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">
              {user.display_name}
            </div>
          </div>
        </button>

        <div className="flex items-center gap-2">
        <GlobalSearch />
        {/* Desktop quick links */}
        <nav className="hidden md:flex items-center gap-0.5 lg:gap-1">
          <NavLink
            to="/"
            end
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Inventario
          </NavLink>
          <NavLink
            to="/locations"
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Ubicaciones
          </NavLink>
          <NavLink
            to="/shopping"
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium flex items-center gap-1.5 ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Compras
            {lowStockCount > 0 && (
              <span className="px-1.5 py-0.5 text-[11px] rounded-full bg-[#D97706] text-white font-bold">
                {lowStockCount}
              </span>
            )}
          </NavLink>
          <NavLink
            to="/loans"
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Préstamos
          </NavLink>
          <NavLink
            to="/inbox"
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium flex items-center gap-1.5 ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Correo
            {inboxPendingCount > 0 && (
              <span className="px-1.5 py-0.5 text-[11px] rounded-full bg-[#2563EB] text-white font-bold">
                {inboxPendingCount}
              </span>
            )}
          </NavLink>
          <NavLink
            to="/import-export"
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Excel / CSV
          </NavLink>
          <NavLink
            to="/settings"
            className={({ isActive }) =>
              `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium ${
                isActive
                  ? "bg-[#D97706]/15 text-[#D97706]"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800"
              }`
            }
          >
            Ajustes
          </NavLink>
          <NavLink
            to="/add"
            className="ml-2 whitespace-nowrap px-3.5 py-1.5 rounded-lg text-sm font-semibold bg-[#D97706] text-white hover:bg-[#B45309]"
          >
            + Agregar
          </NavLink>
        </nav>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 w-full max-w-5xl mx-auto px-3 sm:px-5 py-4 pb-24 md:pb-8">
        {children}
      </main>

      {/* Mobile Bottom Nav */}
      <nav className="no-print md:hidden fixed bottom-0 inset-x-0 z-30 bg-white/95 dark:bg-[#1C2024]/95 backdrop-blur border-t border-slate-200 dark:border-slate-800 px-2 pb-[env(safe-area-inset-bottom)]">
        <div className="grid grid-cols-5 items-center h-16">
          <NavLink to="/" end className={navClass}>
            <Archive className="w-5 h-5" />
            <span>Inventario</span>
          </NavLink>
          <NavLink to="/locations" className={navClass}>
            <FolderTree className="w-5 h-5" />
            <span>Ubicaciones</span>
          </NavLink>
          <div className="flex justify-center">
            <NavLink
              to="/add"
              className="flex items-center justify-center w-12 h-12 -mt-4 rounded-2xl bg-[#D97706] text-white shadow-lg shadow-[#D97706]/30 active:scale-95 transition-transform"
              aria-label="Agregar ítem"
            >
              <PackagePlus className="w-6 h-6" />
            </NavLink>
          </div>
          <NavLink to="/shopping" className={navClass}>
            <div className="relative">
              <ShoppingCart className="w-5 h-5" />
              {lowStockCount > 0 && (
                <span className="absolute -top-1.5 -right-2 min-w-4 h-4 px-1 rounded-full bg-[#D97706] text-white text-[10px] font-bold flex items-center justify-center">
                  {lowStockCount}
                </span>
              )}
            </div>
            <span>Compras</span>
          </NavLink>
          <button
            type="button"
            onClick={() => setMoreOpen(true)}
            className="flex flex-col items-center justify-center gap-0.5 text-[11px] font-medium py-1.5 px-2 text-slate-500 dark:text-slate-400"
          >
            <div className="relative">
              <Menu className="w-5 h-5" />
              {inboxPendingCount > 0 && (
                <span className="absolute -top-1.5 -right-2 min-w-4 h-4 px-1 rounded-full bg-[#2563EB] text-white text-[10px] font-bold flex items-center justify-center">
                  {inboxPendingCount}
                </span>
              )}
            </div>
            <span>Más</span>
          </button>
        </div>
      </nav>

      {/* More Drawer */}
      {moreOpen && (
        <div
          className="no-print fixed inset-0 z-50 bg-black/50 flex items-end md:hidden"
          onClick={() => setMoreOpen(false)}
        >
          <div
            className="w-full bg-white dark:bg-[#1C2024] rounded-t-2xl p-5 space-y-2"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between pb-2 border-b border-slate-200 dark:border-slate-800">
              <span className="font-semibold">Más opciones</span>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                className="p-1.5 rounded-lg bg-slate-100 dark:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <button
              type="button"
              onClick={() => {
                setMoreOpen(false);
                navigate("/loans");
              }}
              className="w-full flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 text-left"
            >
              <Handshake className="w-5 h-5 text-[#2563EB]" />
              <span className="font-medium">Préstamos de herramientas</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setMoreOpen(false);
                navigate("/inbox");
              }}
              className="w-full flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 text-left"
            >
              <Inbox className="w-5 h-5 text-[#D97706]" />
              <span className="font-medium flex-1">Compras por correo</span>
              {inboxPendingCount > 0 && (
                <span className="px-2 py-0.5 text-xs rounded-full bg-[#2563EB] text-white font-bold">
                  {inboxPendingCount}
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => {
                setMoreOpen(false);
                navigate("/import-export");
              }}
              className="w-full flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 text-left"
            >
              <FileSpreadsheet className="w-5 h-5 text-emerald-600" />
              <span className="font-medium">Importar / Exportar Excel & CSV</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setMoreOpen(false);
                navigate("/settings");
              }}
              className="w-full flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 text-left"
            >
              <Settings className="w-5 h-5 text-[#D97706]" />
              <span className="font-medium">Ajustes, Usuarios y Respaldos</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setMoreOpen(false);
                onLogout();
              }}
              className="w-full flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-red-50 dark:hover:bg-red-950/30 text-red-600 text-left"
            >
              <LogOut className="w-5 h-5" />
              <span className="font-medium">Cerrar sesión</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
