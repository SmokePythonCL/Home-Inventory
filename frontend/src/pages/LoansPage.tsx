import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Copy, Handshake } from "lucide-react";
import { Loan } from "../types";
import { apiFetch } from "../utils/api";

interface LoansPageProps {
  onStatsChange?: () => void;
}

export function LoansPage({ onStatsChange }: LoansPageProps) {
  const [loans, setLoans] = useState<Loan[]>([]);
  const [activeOnly, setActiveOnly] = useState(true);
  const [copiedId, setCopiedId] = useState<number | null>(null);

  const load = async () => {
    const data = await apiFetch<Loan[]>(
      `/api/loans?active_only=${activeOnly ? "true" : "false"}`
    );
    setLoans(data);
  };

  useEffect(() => {
    load();
  }, [activeOnly]);

  const handleReturn = async (loanId: number) => {
    await apiFetch(`/api/loans/${loanId}/return`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    onStatsChange?.();
    load();
  };

  const handleCopyReminder = async (loan: Loan) => {
    const msg = `Hola ${loan.borrower_name}, ¿cómo estás? Te recuerdo que tienes "${loan.item_name}" desde el ${loan.loaned_at}${
      loan.due_date ? ` (devolución estimada: ${loan.due_date})` : ""
    }. ¡Avísame cuando puedas devolverlo!`;
    await navigator.clipboard.writeText(msg);
    setCopiedId(loan.id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold">Préstamos</h1>
          <p className="text-xs text-slate-500">
            Control de herramientas y objetos prestados
          </p>
        </div>

        <div className="flex rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#1C2024] p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setActiveOnly(true)}
            className={`px-3 py-1.5 rounded-lg font-medium ${
              activeOnly ? "bg-[#D97706] text-white" : "text-slate-500"
            }`}
          >
            Activos
          </button>
          <button
            type="button"
            onClick={() => setActiveOnly(false)}
            className={`px-3 py-1.5 rounded-lg font-medium ${
              !activeOnly ? "bg-[#D97706] text-white" : "text-slate-500"
            }`}
          >
            Historial
          </button>
        </div>
      </div>

      {loans.length === 0 ? (
        <div className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-8 text-center space-y-2">
          <Handshake className="w-10 h-10 mx-auto text-slate-400" />
          <div className="font-semibold text-sm">
            No hay préstamos {activeOnly ? "activos" : "registrados"}
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          {loans.map((loan) => (
            <div
              key={loan.id}
              className="bg-white dark:bg-[#1C2024] border border-slate-200 dark:border-slate-800 rounded-2xl p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Link
                    to={`/items/${loan.item_id}`}
                    className="font-semibold text-sm hover:text-[#D97706]"
                  >
                    {loan.item_name}
                  </Link>
                  {loan.is_overdue && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-red-500/15 text-red-600">
                      Vencido
                    </span>
                  )}
                  {loan.returned_at && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/15 text-emerald-600">
                      Devuelto {loan.returned_at}
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-500">
                  Prestado a <strong>{loan.borrower_name}</strong>
                  {loan.borrower_contact ? ` (${loan.borrower_contact})` : ""} ·{" "}
                  {loan.loaned_at}
                  {loan.due_date ? ` → Límite: ${loan.due_date}` : ""}
                </div>
              </div>

              {!loan.returned_at && (
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleCopyReminder(loan)}
                    className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-medium flex items-center gap-1"
                  >
                    {copiedId === loan.id ? (
                      <Check className="w-3.5 h-3.5 text-emerald-500" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                    Recordatorio
                  </button>
                  <button
                    type="button"
                    onClick={() => handleReturn(loan.id)}
                    className="px-3 py-1.5 rounded-xl bg-[#2563EB] text-white text-xs font-semibold"
                  >
                    Marcar devuelto
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
