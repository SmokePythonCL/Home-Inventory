import { useEffect, useRef, useState } from "react";

interface TurnstileApi {
  render: (el: HTMLElement, options: Record<string, unknown>) => string;
  remove: (id: string) => void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

const SCRIPT_URL = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
let scriptPromise: Promise<TurnstileApi> | null = null;

function loadTurnstile(): Promise<TurnstileApi> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  scriptPromise ??= new Promise((resolve, reject) => {
    const fail = () => {
      script.remove();
      scriptPromise = null; // the next mount tries again
      reject(new Error("turnstile"));
    };
    const script = document.createElement("script");
    script.src = SCRIPT_URL;
    script.async = true;
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : fail());
    script.onerror = fail;
    document.head.append(script);
  });
  return scriptPromise;
}

/** Cloudflare captcha. A token works once: change `key` to ask for another. */
export function TurnstileWidget({
  siteKey,
  onToken,
}: {
  siteKey: string;
  onToken: (token: string | null) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);
  const callback = useRef(onToken);
  callback.current = onToken;

  useEffect(() => {
    let widgetId: string | null = null;
    let active = true;
    loadTurnstile()
      .then((api) => {
        if (!active || !container.current) return;
        widgetId = api.render(container.current, {
          sitekey: siteKey,
          action: "login",
          language: "es",
          size: "flexible",
          theme: document.documentElement.classList.contains("dark") ? "dark" : "light",
          callback: (token: string) => {
            setFailed(false);
            callback.current(token);
          },
          "expired-callback": () => callback.current(null),
          "error-callback": () => {
            callback.current(null);
            setFailed(true);
          },
        });
      })
      .catch(() => active && setFailed(true));
    return () => {
      active = false;
      if (widgetId) window.turnstile?.remove(widgetId);
    };
  }, [siteKey]);

  return (
    <div>
      <div ref={container} />
      {failed && (
        <p className="text-xs text-red-600 dark:text-red-400" role="alert">
          No se pudo cargar la verificación anti-bots. Desactiva el bloqueador de anuncios para este sitio o
          recarga la página.
        </p>
      )}
    </div>
  );
}
