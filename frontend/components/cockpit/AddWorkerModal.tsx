'use client';

import { useEffect, useState } from 'react';
import { Plus, X } from 'lucide-react';
import { apiRequest } from '@/lib/api/client';

type SiteRow = { id: string; name: string };

const SKILL_OPTIONS = ['mason', 'bar_bender', 'helper', 'vibrator_op', 'carpenter', 'plumber', 'electrician'];

export function AddWorkerButton() {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [skill, setSkill] = useState('mason');
  const [dailyRate, setDailyRate] = useState('700');
  const [siteId, setSiteId] = useState('');
  const [sites, setSites] = useState<SiteRow[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState(false);

  useEffect(() => {
    if (!open) return;
    void (async () => {
      try {
        const data = await apiRequest<Array<{ id?: string; site_id?: string; name?: string }> | { items?: Array<{ id?: string; site_id?: string; name?: string }>; sites?: Array<{ id?: string; site_id?: string; name?: string }> }>('/sites');
        const rows = Array.isArray(data) ? data : (data?.items ?? data?.sites ?? []);
        const clean: SiteRow[] = rows
          .map((s: { id?: string; site_id?: string; name?: string }) => ({
            id: String(s.id ?? s.site_id ?? ''),
            name: String(s.name ?? 'Site'),
          }))
          .filter((s: SiteRow) => Boolean(s.id));
        setSites(clean);
        if (clean[0]?.id && !siteId) setSiteId(clean[0].id);
      } catch {}
    })();
  }, [open, siteId]);

  const submit = async () => {
    setError(null);
    setOk(false);
    if (!name.trim()) {
      setError('Enter the worker name.');
      return;
    }
    setSaving(true);
    try {
      await apiRequest('/workers', {
        method: 'POST',
        idempotencyKey: crypto.randomUUID(),
        body: {
          name: name.trim(),
          skills: [skill],
          daily_rate: String(Number(dailyRate) || 0),
          ...(siteId ? { site_id: siteId } : {}),
        },
      });
      setOk(true);
      setName('');
      setTimeout(() => {
        setOpen(false);
        setOk(false);
        window.location.reload();
      }, 600);
    } catch (e: unknown) {
      const err = e as { details?: Array<{ field?: string; issue?: string }>; message?: string };
      if (Array.isArray(err?.details) && err.details.length > 0) {
        setError(err.details.map((d) => `${d.field ? `${d.field}: ` : ''}${d.issue ?? ''}`).join(' | '));
      } else {
        setError(err?.message ?? 'Could not add worker. Check details and try again.');
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-6 right-24 z-30 inline-flex items-center gap-2 rounded-full bg-[#E85D4A] px-4 py-3 text-sm font-semibold text-white shadow-lg transition hover:bg-[#D94E3B]"
      >
        <Plus size={16} /> Add worker
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl ring-1 ring-stone-200">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-lg font-semibold text-stone-900">Add worker</h3>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close"
                className="rounded-full p-1.5 text-stone-500 hover:bg-stone-100"
              >
                <X size={18} />
              </button>
            </div>

            <div className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">Worker name</label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Ramesh Patil"
                  className="w-full rounded-xl border border-stone-300 px-3 py-2 text-sm text-stone-900 outline-none focus:border-[#E85D4A]"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">Primary skill</label>
                <select
                  value={skill}
                  onChange={(e) => setSkill(e.target.value)}
                  className="w-full rounded-xl border border-stone-300 px-3 py-2 text-sm text-stone-900 outline-none focus:border-[#E85D4A]"
                >
                  {SKILL_OPTIONS.map((s) => (
                    <option key={s} value={s}>{s.replace('_', ' ').replace(/\b\w/g, (c) => c.toUpperCase())}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-stone-700">Daily rate (INR)</label>
                <input
                  type="number"
                  min={0}
                  value={dailyRate}
                  onChange={(e) => setDailyRate(e.target.value)}
                  className="w-full rounded-xl border border-stone-300 px-3 py-2 text-sm text-stone-900 outline-none focus:border-[#E85D4A]"
                />
              </div>

              {sites.length > 0 && (
                <div>
                  <label className="mb-1 block text-xs font-medium text-stone-700">Site</label>
                  <select
                    value={siteId}
                    onChange={(e) => setSiteId(e.target.value)}
                    className="w-full rounded-xl border border-stone-300 px-3 py-2 text-sm text-stone-900 outline-none focus:border-[#E85D4A]"
                  >
                    {sites.map((s) => (
                      <option key={s.id} value={s.id}>{s.name}</option>
                    ))}
                  </select>
                </div>
              )}

              {error && <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">{error}</p>}
              {ok && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">Worker added.</p>}
            </div>

            <div className="mt-6 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded-full border border-stone-300 px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={saving || !name.trim()}
                onClick={() => void submit()}
                className="rounded-full bg-[#E85D4A] px-5 py-2 text-sm font-semibold text-white hover:bg-[#D94E3B] disabled:opacity-50"
              >
                {saving ? 'Adding...' : 'Add worker'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
