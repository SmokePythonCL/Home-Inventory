import { KeyboardEvent, useEffect, useRef, useState } from "react";
import { MessageSquare, Send, X } from "lucide-react";
import { ChatTurn } from "../types";
import { ApiError } from "../utils/api";

interface AiRefineChatProps {
  /** Sends one request with the turns before it; resolves to the model's reply. */
  onSend: (message: string, history: ChatTurn[]) => Promise<string>;
  placeholder: string;
  disabled?: boolean;
}

/**
 * Conversation with the model about what it just read. Each turn changes the
 * reading through onSend; the chat itself only keeps the transcript.
 *
 * Not a <form>: it lives inside the item form, and Enter must not save the item.
 */
export function AiRefineChat({ onSend, placeholder, disabled }: AiRefineChatProps) {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest" });
  }, [turns, sending]);

  const send = async () => {
    const message = draft.trim();
    if (!message || sending) return;
    setSending(true);
    setError(null);
    try {
      const reply = await onSend(message, turns);
      setTurns((prev) => [
        ...prev,
        { role: "user", content: message },
        { role: "assistant", content: reply },
      ]);
      setDraft("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo hablar con la IA");
    } finally {
      setSending(false);
      inputRef.current?.focus();
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send();
    }
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={disabled}
        className="px-3 py-2 rounded-xl border border-[#7C3AED]/40 text-[#7C3AED] dark:text-violet-300 text-xs font-semibold flex items-center justify-center gap-1.5 disabled:opacity-50"
      >
        <MessageSquare className="w-4 h-4" />
        Ajustar con IA
      </button>
    );
  }

  return (
    <div className="rounded-xl border border-[#7C3AED]/30 bg-violet-50/60 dark:bg-violet-950/20 p-2.5 space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-[#7C3AED] dark:text-violet-300 flex items-center gap-1.5">
          <MessageSquare className="w-3.5 h-3.5" />
          Ajustar con IA
        </span>
        <button
          type="button"
          onClick={() => setOpen(false)}
          aria-label="Cerrar chat"
          className="p-1 rounded-lg text-slate-500 hover:bg-slate-200/60 dark:hover:bg-slate-800"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {turns.length > 0 && (
        <div className="max-h-56 overflow-y-auto space-y-1.5" aria-live="polite">
          {turns.map((t, i) => (
            <div
              key={i}
              className={`text-xs px-2.5 py-1.5 rounded-lg max-w-[85%] whitespace-pre-wrap ${
                t.role === "user"
                  ? "ml-auto bg-[#7C3AED] text-white"
                  : "bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800"
              }`}
            >
              {t.content}
            </div>
          ))}
          {sending && <div className="text-xs text-slate-500 px-1">Pensando...</div>}
          <div ref={endRef} />
        </div>
      )}
      {turns.length === 0 && sending && <div className="text-xs text-slate-500 px-1">Pensando...</div>}

      {error && <div className="text-xs text-red-600">{error}</div>}

      <div className="flex items-end gap-2">
        <textarea
          ref={inputRef}
          rows={1}
          value={draft}
          maxLength={1000}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          aria-label="Mensaje para la IA"
          className="flex-1 resize-none px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#15181B] text-sm"
        />
        <button
          type="button"
          onClick={() => void send()}
          disabled={sending || !draft.trim()}
          aria-label="Enviar"
          className="p-2.5 rounded-xl bg-[#7C3AED] text-white disabled:opacity-50"
        >
          <Send className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}
