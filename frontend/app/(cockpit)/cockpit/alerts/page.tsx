"use client";

import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

type Obligation = {
  id: string;
  title?: string;
  description?: string;
  payee_name?: string;
  amount: number | string;
  paid_amount: number | string;
  status: string;
  due_on?: string;
};

type WaMessage = {
  id: string;
  body: string;
  status: string;
  provider_id?: string | null;
  created_at?: string;
};

export default function PaydayAlertsPage() {
  const [obligations, setObligations] = useState<Obligation[]>([]);
  const [messages, setMessages] = useState<WaMessage[]>([]);
  const [filter, setFilter] = useState<"ALL" | "OPEN" | "PAID">("ALL");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [dispatching, setDispatching] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);

  async function loadAll() {
    try {
      const [obRes, waRes] = await Promise.all([
        fetch(`${API}/payment-obligations?limit=50`, { credentials: "include" }),
        fetch(`${API}/whatsapp/outbound`, { credentials: "include" }),
      ]);
      if (obRes.ok) {
        const d = await obRes.json();
        setObligations(d.items || []);
      }
      if (waRes.ok) {
        const w = await waRes.json();
        setMessages(w.items || []);
      }
    } catch (e) {
      setBanner(`Load error: ${String(e)}`);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function markPaidAndNotify(ob: Obligation) {
    const remaining = Number(ob.amount) - Number(ob.paid_amount || 0);
    if (remaining <= 0) return;
    setBusyId(ob.id);
    setBanner(null);
    try {
      const today = new Date().toISOString().slice(0, 10);
      const payRes = await fetch(`${API}/payment-obligations/${ob.id}/payments`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": `pay-${ob.id}-${Date.now()}`,
        },
        body: JSON.stringify({ amount: remaining, paid_on: today }),
      });
      if (!payRes.ok) {
        const err = await payRes.text();
        setBanner(`Payment failed: ${err}`);
      } else {
        await fetch(`${API}/whatsapp/outbound/dispatch`, {
          method: "POST",
          credentials: "include",
        });
        setBanner("Payment recorded & WhatsApp payday alert dispatched.");
        await loadAll();
      }
    } finally {
      setBusyId(null);
    }
  }

  async function dispatchQueued() {
    setDispatching(true);
    try {
      const res = await fetch(`${API}/whatsapp/outbound/dispatch`, {
        method: "POST",
        credentials: "include",
      });
      const data = await res.json();
      setBanner(`Dispatched ${data.dispatched ?? 0} queued WhatsApp alert(s).`);
      await loadAll();
    } finally {
      setDispatching(false);
    }
  }

  const visibleObligations = obligations.filter((o) =>
    filter === "ALL" ? true : filter === "PAID" ? o.status === "PAID" : o.status !== "PAID"
  );

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Payday &amp; WhatsApp Alerts</h1>
          <p className="text-sm text-gray-500">
            Mark obligations Paid/Unpaid and watch real-time WhatsApp payday notifications dispatch.
          </p>
        </div>
        <button
          onClick={dispatchQueued}
          disabled={dispatching}
          className="px-4 py-2 rounded bg-green-600 text-white text-sm font-medium hover:bg-green-700 disabled:opacity-50"
        >
          {dispatching ? "Dispatching..." : "Dispatch Queued WhatsApp Now"}
        </button>
      </div>

      {banner && (
        <div className="p-3 rounded bg-blue-50 border border-blue-200 text-blue-900 text-sm">
          {banner}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left: Paid / Unpaid Obligations */}
        <div className="border rounded-lg p-4 space-y-4 bg-white">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-lg">Payment Obligations</h2>
            <div className="flex gap-1">
              {(["ALL", "OPEN", "PAID"] as const).map((tab) => (
                <button
                  key={tab}
                  onClick={() => setFilter(tab)}
                  className={`px-3 py-1 rounded text-xs font-medium ${
                    filter === tab ? "bg-black text-white" : "bg-gray-100 text-gray-700"
                  }`}
                >
                  {tab === "OPEN" ? "UNPAID" : tab}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-3">
            {visibleObligations.length === 0 && (
              <p className="text-sm text-gray-500">No obligations in this filter.</p>
            )}
            {visibleObligations.map((ob) => {
              const isPaid = ob.status === "PAID";
              return (
                <div
                  key={ob.id}
                  className="border rounded p-3 flex items-center justify-between gap-3"
                >
                  <div>
                    <div className="font-medium text-sm">
                      {ob.payee_name || ob.title || ob.description || `Obligation #${ob.id.slice(0, 8)}`}
                    </div>
                    <div className="text-xs text-gray-500">
                      Total: ₹{Number(ob.amount).toLocaleString("en-IN")} | Paid: ₹
                      {Number(ob.paid_amount || 0).toLocaleString("en-IN")}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`px-2 py-0.5 rounded text-xs font-semibold ${
                        isPaid ? "bg-green-100 text-green-800" : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {isPaid ? "PAID" : "UNPAID"}
                    </span>
                    {!isPaid && (
                      <button
                        onClick={() => markPaidAndNotify(ob)}
                        disabled={busyId === ob.id}
                        className="px-3 py-1 rounded bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
                      >
                        {busyId === ob.id ? "Paying..." : "Pay & Notify"}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Right: Live WhatsApp Outbox */}
        <div className="border rounded-lg p-4 space-y-4 bg-white">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-lg">Live WhatsApp Outbox</h2>
            <button onClick={loadAll} className="text-xs text-indigo-600 underline">
              Refresh
            </button>
          </div>

          <div className="space-y-3 max-h-[500px] overflow-y-auto">
            {messages.length === 0 && (
              <p className="text-sm text-gray-500">
                No WhatsApp alerts yet. Click &quot;Pay &amp; Notify&quot; on an unpaid obligation.
              </p>
            )}
            {messages.map((m) => (
              <div key={m.id} className="border rounded p-3 bg-green-50/40 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-mono text-gray-500">#{m.id.slice(0, 8)}</span>
                  <span
                    className={`px-2 py-0.5 rounded text-xs font-semibold ${
                      m.status === "SENT"
                        ? "bg-green-100 text-green-800"
                        : m.status === "QUEUED"
                        ? "bg-yellow-100 text-yellow-800"
                        : "bg-gray-200 text-gray-700"
                    }`}
                  >
                    {m.status}
                  </span>
                </div>
                <p className="text-sm text-gray-900 whitespace-pre-wrap">{m.body}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}