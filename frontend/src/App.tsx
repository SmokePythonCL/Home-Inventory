import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { StatsResponse, User } from "./types";
import { apiFetch } from "./utils/api";
import { Layout } from "./components/Layout";
import { LoginPage } from "./pages/LoginPage";
import { InventoryPage } from "./pages/InventoryPage";

const LocationsPage = lazy(() =>
  import("./pages/LocationsPage").then((m) => ({ default: m.LocationsPage }))
);
const LocationDetailPage = lazy(() =>
  import("./pages/LocationDetailPage").then((m) => ({
    default: m.LocationDetailPage,
  }))
);
const AddItemPage = lazy(() =>
  import("./pages/AddItemPage").then((m) => ({ default: m.AddItemPage }))
);
const ItemDetailPage = lazy(() =>
  import("./pages/ItemDetailPage").then((m) => ({ default: m.ItemDetailPage }))
);
const ShoppingListPage = lazy(() =>
  import("./pages/ShoppingListPage").then((m) => ({
    default: m.ShoppingListPage,
  }))
);
const LoansPage = lazy(() =>
  import("./pages/LoansPage").then((m) => ({ default: m.LoansPage }))
);
const ImportExportPage = lazy(() =>
  import("./pages/ImportExportPage").then((m) => ({
    default: m.ImportExportPage,
  }))
);
const InboxPage = lazy(() =>
  import("./pages/InboxPage").then((m) => ({ default: m.InboxPage }))
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage }))
);

type ThemeMode = "light" | "dark" | "system";

export default function App() {
  const [loadingAuth, setLoadingAuth] = useState(true);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [captchaSiteKey, setCaptchaSiteKey] = useState<string | null>(null);
  const [lowStockCount, setLowStockCount] = useState(0);
  const [inboxPendingCount, setInboxPendingCount] = useState(0);
  const [theme, setTheme] = useState<ThemeMode>(
    () => (localStorage.getItem("hi_theme") as ThemeMode) || "system"
  );

  useEffect(() => {
    localStorage.setItem("hi_theme", theme);
    const root = document.documentElement;
    const apply = (dark: boolean) => {
      root.classList.toggle("dark", dark);
    };
    if (theme === "dark") {
      apply(true);
    } else if (theme === "light") {
      apply(false);
    } else {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      apply(mq.matches);
      const handler = (e: MediaQueryListEvent) => apply(e.matches);
      mq.addEventListener("change", handler);
      return () => mq.removeEventListener("change", handler);
    }
  }, [theme]);

  const refreshStats = useCallback(async () => {
    try {
      const stats = await apiFetch<StatsResponse>("/api/stats");
      setLowStockCount(stats.low_stock_count);
      setInboxPendingCount(stats.inbox_pending_count);
    } catch {
      // ignore
    }
  }, []);

  // Also when the network returns: opened offline, the app does not know if a captcha is due.
  const loadStatus = useCallback(() => {
    apiFetch<{ needs_setup: boolean; user: User | null; captcha_site_key: string | null }>("/api/auth/status")
      .then((res) => {
        setCaptchaSiteKey(res.captcha_site_key);
        setNeedsSetup(res.needs_setup);
        setUser(res.user);
        if (res.user) refreshStats();
      })
      .catch(() => {})
      .finally(() => setLoadingAuth(false));
  }, [refreshStats]);

  useEffect(() => {
    loadStatus();
    window.addEventListener("online", loadStatus);
    // The session ended: back to the login, with the captcha this network needs now.
    const signedOut = () => {
      setUser(null);
      loadStatus();
    };
    window.addEventListener("hi:unauthorized", signedOut);
    return () => {
      window.removeEventListener("online", loadStatus);
      window.removeEventListener("hi:unauthorized", signedOut);
    };
  }, [loadStatus]);

  const handleLogout = async () => {
    await apiFetch("/api/auth/logout", { method: "POST" });
    setUser(null);
    loadStatus();
  };

  if (loadingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F7F8FA] dark:bg-[#14171A] text-sm text-slate-500">
        Cargando Inventario del Hogar...
      </div>
    );
  }

  if (!user) {
    return (
      <LoginPage
        needsSetup={needsSetup}
        captchaSiteKey={captchaSiteKey}
        onCaptchaMissing={loadStatus}
        onAuthenticated={(u) => {
          setUser(u);
          setNeedsSetup(false);
          refreshStats();
        }}
      />
    );
  }

  return (
    <BrowserRouter>
      <Layout
        user={user}
        lowStockCount={lowStockCount}
        inboxPendingCount={inboxPendingCount}
        onLogout={handleLogout}
      >
        <Suspense
          fallback={
            <div className="py-12 text-center text-sm text-slate-500">
              Cargando...
            </div>
          }
        >
          <Routes>
            <Route
              path="/"
              element={<InventoryPage onStatsChange={refreshStats} />}
            />
            <Route path="/locations" element={<LocationsPage />} />
            <Route path="/locations/:id" element={<LocationDetailPage />} />
            <Route path="/l/:shortCode" element={<LocationDetailPage />} />
            <Route
              path="/add"
              element={<AddItemPage onStatsChange={refreshStats} />}
            />
            <Route
              path="/items/:id"
              element={<ItemDetailPage onStatsChange={refreshStats} />}
            />
            <Route
              path="/shopping"
              element={<ShoppingListPage onStatsChange={refreshStats} />}
            />
            <Route
              path="/loans"
              element={<LoansPage onStatsChange={refreshStats} />}
            />
            <Route path="/import-export" element={<ImportExportPage />} />
            <Route
              path="/inbox"
              element={<InboxPage onStatsChange={refreshStats} />}
            />
            <Route
              path="/settings"
              element={
                <SettingsPage
                  user={user}
                  theme={theme}
                  onThemeChange={setTheme}
                  onLogout={handleLogout}
                />
              }
            />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </Layout>
    </BrowserRouter>
  );
}
