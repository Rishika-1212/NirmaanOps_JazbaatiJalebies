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

function detectDarkMode(): boolean {
  if (typeof window === "undefined") return false;
  const html = document.documentElement;
  const body = document.body;
  const cockpit = document.querySelector(".cockpit");
  const cockpitTheme = cockpit?.getAttribute("data-theme");
  if (cockpitTheme === "dark") return true;
  if (cockpitTheme === "light") return false;
  if (
    html.classList.contains("dark") ||
    body.classList.contains("dark") ||
    html.getAttribute("data-theme") === "dark" ||
    body.getAttribute("data-theme") === "dark"
  ) {
    return true;
  }
  const bg = window.getComputedStyle(body).backgroundColor;
  const m = bg.match(/\d+/g);
  if (m && m.length >= 3) {
    const lum = 0.299 * Number(m[0]) + 0.587 * Number(m[1]) + 0.114 * Number(m[2]);
    return lum < 128;
  }
  return false;
}

export default function PaydayAlertsPage() {
  const [obligations, setObligations] = useState<Obligation[]>([]);
  const [messages, setMessages] = useState<WaMessage[]>([]);
  const [filter, setFilter] = useState<"ALL" | "OPEN" | "PAID">("ALL");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [dispatching, setDispatching] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [isDark, setIsDark] = useState(false);

  useEffect(() => {
    const sync = () => setIsDark(detectDarkMode());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    obs.observe(document.body, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    const cockpit = document.querySelector(".cockpit");
    if (cockpit) {
      obs.observe(cockpit, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    }
    return () => obs.disconnect();
  }, []);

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

  // Exact tokens from globals.css
  const cardStyle = {
    backgroundColor: isDark ? "#1a1c20" : "#ffffff",
    borderColor: isDark ? "#2c3036" : "#c8ccd2",
    color: isDark ? "#f4f5f7" : "#111214",
  };
  const subItemStyle = {
    backgroundColor: isDark ? "#111214" : "#f0f1f3",
    borderColor: isDark ? "#2c3036" : "#c8ccd2",
  };
  const headingColor = isDark ? "#f4f5f7" : "#111214";
  const mutedColor = isDark ? "#9ca3af" : "#525760";

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight" style={{ color: headingColor }}>
            Payday &amp; WhatsApp Alerts
          </h1>
          <p className="text-sm mt-1" style={{ color: mutedColor }}>
            Mark obligations Paid/Unpaid and watch real-time WhatsApp payday notifications dispatch.
          </p>
        </div>
        <button
          onClick={dispatchQueued}
          disabled={dispatching}
          className="px-4 py-2 rounded-lg text-white text-sm font-medium transition disabled:opacity-50"
          style={{ backgroundColor: "#22c55e" }}
        >
          {dispatching ? "Dispatching..." : "Dispatch Queued WhatsApp Now"}
        </button>
      </div>

      {banner && (
        <div
          className="p-3.5 rounded-lg border text-sm"
          style={{
            backgroundColor: isDark ? "rgba(34,197,94,0.12)" : "rgba(34,197,94,0.1)",
            borderColor: isDark ? "rgba(34,197,94,0.35)" : "rgba(34,197,94,0.4)",
            color: isDark ? "#86efac" : "#166534",
          }}
        >
          {banner}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left: Paid / Unpaid Obligations */}
        <div className="rounded-xl border p-5 space-y-4" style={cardStyle}>
          <div className="flex items-center justify-between gap-2">
            <h2 className="font-semibold text-base" style={{ color: headingColor }}>
              Payment Obligations
            </h2>
            <div className="flex gap-1 p-1 rounded-lg border" style={subItemStyle}>
              {(["ALL", "OPEN", "PAID"] as const).map((tab) => {
                const active = filter === tab;
                return (
                  <button
                    key={tab}
                    onClick={() => setFilter(tab)}
                    className="px-3 py-1 rounded-md text-xs font-medium transition"
                    style={
                      active
                        ? { backgroundColor: "#f24e5b", color: "#ffffff" }
                        : { color: mutedColor }
                    }
                  >
                    {tab === "OPEN" ? "UNPAID" : tab}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-3">
            {visibleObligations.length === 0 && (
              <div
                className="rounded-lg border border-dashed p-6 text-center text-sm"
                style={{ borderColor: cardStyle.borderColor, color: mutedColor }}
              >
                No obligations in this filter.
              </div>
            )}
            {visibleObligations.map((ob) => {
              const isPaid = ob.status === "PAID";
              return (
                <div
                  key={ob.id}
                  className="rounded-lg border p-3.5 flex items-center justify-between gap-3"
                  style={subItemStyle}
                >
                  <div>
                    <div className="font-medium text-sm" style={{ color: headingColor }}>
                      {ob.payee_name || ob.title || ob.description || `Obligation #${ob.id.slice(0, 8)}`}
                    </div>
                    <div className="text-xs mt-0.5" style={{ color: mutedColor }}>
                      Total: ₹{Number(ob.amount).toLocaleString("en-IN")} · Paid: ₹
                      {Number(ob.paid_amount || 0).toLocaleString("en-IN")}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span
                      className="px-2.5 py-0.5 rounded-full text-xs font-semibold border"
                      style={
                        isPaid
                          ? {
                              backgroundColor: "rgba(34,197,94,0.15)",
                              color: isDark ? "#4ade80" : "#166534",
                              borderColor: "rgba(34,197,94,0.35)",
                            }
                          : {
                              backgroundColor: "rgba(245,158,11,0.15)",
                              color: isDark ? "#fbbf24" : "#92400e",
                              borderColor: "rgba(245,158,11,0.35)",
                            }
                      }
                    >
                      {isPaid ? "PAID" : "UNPAID"}
                    </span>
                    {!isPaid && (
                      <button
                        onClick={() => markPaidAndNotify(ob)}
                        disabled={busyId === ob.id}
                        className="px-3 py-1.5 rounded-lg text-white text-xs font-medium transition disabled:opacity-50"
                        style={{ backgroundColor: "#f24e5b" }}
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
        <div className="rounded-xl border p-5 space-y-4" style={cardStyle}>
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-base" style={{ color: headingColor }}>
              Live WhatsApp Outbox
            </h2>
            <button
              onClick={loadAll}
              className="text-xs font-medium underline"
              style={{ color: mutedColor }}
            >
              Refresh
            </button>
          </div>

          <div className="space-y-3 max-h-[500px] overflow-y-auto pr-1">
            {messages.length === 0 && (
              <div
                className="rounded-lg border border-dashed p-6 text-center text-sm"
                style={{ borderColor: cardStyle.borderColor, color: mutedColor }}
              >
                No WhatsApp alerts yet. Click &quot;Pay &amp; Notify&quot; on an unpaid obligation.
              </div>
            )}
            {messages.map((m) => (
              <div
                key={m.id}
                className="rounded-lg border p-3.5 space-y-1.5"
                style={{
                  backgroundColor: isDark ? "rgba(34,197,94,0.08)" : "rgba(34,197,94,0.06)",
                  borderColor: "rgba(34,197,94,0.3)",
                }}
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-mono" style={{ color: mutedColor }}>
                    #{m.id.slice(0, 8)}
                  </span>
                  <span
                    className="px-2 py-0.5 rounded-full text-xs font-semibold border"
                    style={{
                      backgroundColor:
                        m.status === "SENT" ? "rgba(34,197,94,0.15)" : "rgba(245,158,11,0.15)",
                      color:
                        m.status === "SENT"
                          ? isDark ? "#4ade80" : "#166534"
                          : isDark ? "#fbbf24" : "#92400e",
                      borderColor:
                        m.status === "SENT" ? "rgba(34,197,94,0.35)" : "rgba(245,158,11,0.35)",
                    }}
                  >
                    {m.status}
                  </span>
                </div>
                <p className="text-sm whitespace-pre-wrap leading-relaxed" style={{ color: headingColor }}>
                  {m.body}
                </p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}