'use client';

import { useEffect, useMemo, useState } from 'react';
import { ArrowRightLeft, Briefcase, CalendarCheck2, ClipboardCheck, X } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { apiRequest } from '@/lib/api/client';
import { newId } from '@/lib/offline/db';

export type OpsWorker = {
  id: string;
  name: string;
  trade?: string | null;
  site_id?: string | null;
  site_name?: string | null;
};

type SiteOption = { id: string; name: string };
type TaskOption = { id: string; name: string; site_id?: string | null };

type AuditEntry = {
  id: string;
  date: string;
  workerName: string;
  status: string;
  detail?: string;
};

type Shift = 'FULL' | 'AM' | 'PM';

function unwrapItems(raw: unknown): Array<Record<string, unknown>> {
  if (Array.isArray(raw)) return raw as Array<Record<string, unknown>>;
  if (raw && typeof raw === 'object' && Array.isArray((raw as { items?: unknown }).items)) {
    return (raw as { items: Array<Record<string, unknown>> }).items;
  }
  return [];
}

export function WorkforceOpsBar({
  workers,
  selectedRole,
  onRoleChange,
  onMutated,
  canMutate = true,
  reallocateWorkerId,
  onClearReallocate,
}: {
  workers: OpsWorker[];
  selectedRole: string;
  onRoleChange: (role: string) => void;
  onMutated?: () => void;
  canMutate?: boolean;
  reallocateWorkerId?: string | null;
  onClearReallocate?: () => void;
}) {
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<'assign' | 'attendance' | 'reallocate' | 'audit' | null>(null);
  const [workerId, setWorkerId] = useState<string>(workers[0]?.id ?? '');
  useEffect(() => {
    if (reallocateWorkerId) {
      setWorkerId(reallocateWorkerId);
      setMsg(null);
      setErr(null);
      setMode('reallocate');
      onClearReallocate?.();
    }
  }, [reallocateWorkerId, onClearReallocate]);
  const [sites, setSites] = useState<SiteOption[]>([]);
  const [tasks, setTasks] = useState<TaskOption[]>([]);
  const [siteId, setSiteId] = useState('');
  const [taskId, setTaskId] = useState('');
  const [onDate, setOnDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [shift, setShift] = useState<Shift>('FULL');
  const [hours, setHours] = useState('8');
  const [otHours, setOtHours] = useState('0');
  const [auditLog, setAuditLog] = useState<AuditEntry[]>([]);
  const [loadingAudit, setLoadingAudit] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const workerNames = useMemo(() => new Map(workers.map((w) => [w.id, w.name])), [workers]);

  const roles = useMemo(() => {
    const set = new Set<string>(['ALL']);
    for (const w of workers) {
      if (w.trade && String(w.trade).trim()) set.add(String(w.trade).trim().toUpperCase());
    }
    return Array.from(set);
  }, [workers]);

  const activeWorkerId = workerId || workers[0]?.id || '';
  const activeWorker = workers.find((w) => w.id === activeWorkerId);
  const activeSiteId = siteId || activeWorker?.site_id || sites[0]?.id || '';
  const activeTaskId = taskId || tasks[0]?.id || '';

  useEffect(() => {
    if (!mode || mode === 'audit') return;
    let cancelled = false;
    void (async () => {
      try {
        const [rawSites, rawTasks] = await Promise.all([
          apiRequest<unknown>('/sites').catch(() => []),
          apiRequest<unknown>('/tasks').catch(() => []),
        ]);
        if (cancelled) return;
        const cleanSites = unwrapItems(rawSites)
          .map((s) => ({ id: String(s.id ?? s.site_id ?? ''), name: String(s.name ?? 'Site') }))
          .filter((s) => Boolean(s.id));
        const cleanTasks = unwrapItems(rawTasks)
          .map((tk) => ({
            id: String(tk.id ?? ''),
            name: String(tk.name ?? tk.title ?? 'Task'),
            site_id: tk.site_id ? String(tk.site_id) : null,
          }))
          .filter((tk) => Boolean(tk.id));
        setSites(cleanSites);
        setTasks(cleanTasks);
        if (cleanSites[0]?.id) setSiteId((prev) => prev || cleanSites[0]!.id);
        if (cleanTasks[0]?.id) setTaskId((prev) => prev || cleanTasks[0]!.id);
      } catch {
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [mode]);

  useEffect(() => {
    if (mode !== 'audit') return;
    let cancelled = false;
    setLoadingAudit(true);
    void (async () => {
      try {
        const [rawAtt, rawAsg] = await Promise.all([
          apiRequest<unknown>('/attendance').catch(() => []),
          apiRequest<unknown>('/assignments').catch(() => []),
        ]);
        if (cancelled) return;
        const fromAtt: AuditEntry[] = unwrapItems(rawAtt).map((r) => ({
          id: `att-${String(r.id ?? Math.random())}`,
          date: String(r.on_date ?? r.date ?? ''),
          workerName: workerNames.get(String(r.worker_id ?? '')) ?? String(r.worker_name ?? 'Worker'),
          status: `${String(r.shift ?? 'FULL')} · ${String(r.hours ?? '8')}h`,
          detail: Number(r.ot_hours ?? 0) > 0 ? `OT ${String(r.ot_hours)}h` : 'Attendance',
        }));
        const fromAsg: AuditEntry[] = unwrapItems(rawAsg).map((r) => ({
          id: `asg-${String(r.id ?? Math.random())}`,
          date: String(r.on_date ?? ''),
          workerName: workerNames.get(String(r.worker_id ?? '')) ?? String(r.worker_name ?? 'Worker'),
          status: String(r.status ?? 'ACTIVE'),
          detail: `${String(r.shift ?? 'FULL')} shift · Assignment`,
        }));
        const merged = [...fromAtt, ...fromAsg].sort((a, b) => b.date.localeCompare(a.date));
        setAuditLog((prev) => {
          const seen = new Set(merged.map((m) => m.id));
          return [...prev.filter((p) => !seen.has(p.id)), ...merged].slice(0, 100);
        });
      } finally {
        if (!cancelled) setLoadingAudit(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [mode, workerNames]);

  const submitAssign = async () => {
    setErr(null);
    setMsg(null);
    if (!activeWorkerId) {
      setErr('Select a worker first.');
      return;
    }
    if (!activeTaskId) {
      setErr('No tasks are available yet. Create a task before assigning workers.');
      return;
    }
    setBusy(true);
    try {
      await apiRequest('/assignments', {
        method: 'POST',
        idempotencyKey: newId(),
        body: {
          task_id: activeTaskId,
          worker_ids: [activeWorkerId],
          on_date: onDate,
          shift,
        },
      });
      const taskName = tasks.find((tk) => tk.id === activeTaskId)?.name ?? 'Task';
      setMsg(`Assigned "${taskName}" to ${activeWorker?.name ?? 'worker'} (${shift}).`);
      setAuditLog((prev) => [
        {
          id: `local-${newId()}`,
          date: onDate,
          workerName: activeWorker?.name ?? 'Worker',
          status: 'ACTIVE',
          detail: `${shift} shift · ${taskName}`,
        },
        ...prev,
      ]);
      onMutated?.();
    } catch (e: unknown) {
      setErr((e as { message?: string })?.message ?? 'Could not assign task.');
    } finally {
      setBusy(false);
    }
  };

  const [showNewTask, setShowNewTask] = useState(false);
  const [newTaskName, setNewTaskName] = useState('');
  const [newTaskSiteId, setNewTaskSiteId] = useState('');
  const [newTaskDays, setNewTaskDays] = useState('3');
  const [creatingTask, setCreatingTask] = useState(false);

  const createQuickTask = async () => {
    setErr(null);
    const chosenSite = newTaskSiteId || activeSiteId || sites[0]?.id || '';
    if (!newTaskName.trim()) {
      setErr('Enter a task name first.');
      return;
    }
    if (!chosenSite) {
      setErr('Add a site first before creating a task.');
      return;
    }
    setCreatingTask(true);
    try {
      const created = await apiRequest<{ id?: string; name?: string; data?: { id?: string; name?: string } }>('/tasks', {
        method: 'POST',
        body: {
          site_id: chosenSite,
          name: newTaskName.trim(),
          work_type: 'OTHER',
          planned_start: onDate,
          duration_days: String(Math.max(1, Number(newTaskDays) || 1)),
        },
        idempotencyKey: `task-create-${newId()}`,
      });
      const id = String(created?.id ?? created?.data?.id ?? '');
      const name = String(created?.name ?? created?.data?.name ?? newTaskName.trim());
      if (id) {
        setTasks((prev) => [{ id, name, site_id: chosenSite }, ...prev]);
        setTaskId(id);
      }
      setNewTaskName('');
      setShowNewTask(false);
      setMsg(`Task "${name}" created. Click Save to assign it.`);
    } catch (e: unknown) {
      setErr((e as { message?: string })?.message ?? 'Could not create task.');
    } finally {
      setCreatingTask(false);
    }
  };

  const submitReallocate = async () => {
    setErr(null);
    setMsg(null);
    if (!activeWorkerId) {
      setErr('Select a worker first.');
      return;
    }
    if (!activeSiteId) {
      setErr('Select the destination site.');
      return;
    }
    setBusy(true);
    try {
      await apiRequest(`/workers/${encodeURIComponent(activeWorkerId)}`, {
        method: 'PATCH',
        idempotencyKey: newId(),
        body: { site_id: activeSiteId },
      });
      const siteName = sites.find((s) => s.id === activeSiteId)?.name ?? 'new site';
      let taskLabel = '';
      const chosenTask = tasks.find((tk) => tk.id === taskId && (!tk.site_id || tk.site_id === activeSiteId));
      if (chosenTask) {
        await apiRequest('/assignments', {
          method: 'POST',
          idempotencyKey: newId(),
          body: {
            task_id: chosenTask.id,
            worker_ids: [activeWorkerId],
            on_date: onDate,
            shift,
          },
        });
        taskLabel = ` · Task: ${chosenTask.name}`;
      }
      setMsg(`Reallocated ${activeWorker?.name ?? 'worker'} to ${siteName}${taskLabel}.`);
      setAuditLog((prev) => [
        {
          id: `local-${newId()}`,
          date: onDate,
          workerName: activeWorker?.name ?? 'Worker',
          status: 'REALLOCATED',
          detail: `${siteName}${taskLabel}`,
        },
        ...prev,
      ]);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['workforce'] }),
        queryClient.invalidateQueries({ queryKey: ['sites'] }),
        queryClient.invalidateQueries({ queryKey: ['overview'] }),
        queryClient.invalidateQueries({ queryKey: ['audit'] }),
      ]);
      onMutated?.();
    } catch (e: unknown) {
      setErr((e as { message?: string })?.message ?? 'Could not reallocate worker.');
    } finally {
      setBusy(false);
    }
  };

  const submitAttendance = async () => {
    setErr(null);
    setMsg(null);
    if (!activeWorkerId) {
      setErr('Select a worker first.');
      return;
    }
    if (!activeSiteId) {
      setErr('Select a site before marking attendance.');
      return;
    }
    const hrsNum = Number(hours);
    const otNum = Number(otHours);
    if (!Number.isFinite(hrsNum) || hrsNum < 0 || hrsNum > 24 || !Number.isFinite(otNum) || otNum < 0 || otNum > 24) {
      setErr('Hours and overtime must be between 0 and 24.');
      return;
    }
    setBusy(true);
    try {
      await apiRequest('/attendance', {
        method: 'POST',
        idempotencyKey: newId(),
        body: {
          site_id: activeSiteId,
          on_date: onDate,
          entries: [
            {
              worker_id: activeWorkerId,
              shift,
              hours: String(hrsNum),
              ot_hours: String(otNum),
            },
          ],
        },
      });
      setMsg(`Marked ${activeWorker?.name ?? 'worker'} (${shift}, ${hrsNum}h) for ${onDate}.`);
      setAuditLog((prev) => [
        {
          id: `local-${newId()}`,
          date: onDate,
          workerName: activeWorker?.name ?? 'Worker',
          status: `${shift} · ${hrsNum}h`,
          detail: otNum > 0 ? `OT ${otNum}h` : 'Attendance',
        },
        ...prev,
      ]);
      onMutated?.();
    } catch (e: unknown) {
      setErr((e as { message?: string })?.message ?? 'Could not record attendance.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-[#141414] px-3.5 py-2.5 text-white">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter workers by role">
        <span className="mr-1 text-xs uppercase tracking-wider text-white/60">Role</span>
        {roles.map((r) => (
          <button
            key={r}
            type="button"
            aria-pressed={selectedRole === r}
            onClick={() => onRoleChange(r)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              selectedRole === r ? 'bg-[#E85D4A] text-white' : 'bg-white/10 text-white/80 hover:bg-white/20'
            }`}
          >
            {r.replace(/_/g, ' ')}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {canMutate && (
          <>
            <button
              type="button"
              onClick={() => {
                setMode('reallocate');
                setMsg(null);
                setErr(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-white/12 px-3 py-1.5 text-xs font-medium hover:bg-white/20"
            >
              <ArrowRightLeft size={13} /> Reallocate
            </button>
            <button
              type="button"
              onClick={() => {
                setMode('assign');
                setMsg(null);
                setErr(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-white/12 px-3 py-1.5 text-xs font-medium hover:bg-white/20"
            >
              <Briefcase size={13} /> Assign task
            </button>
            <button
              type="button"
              onClick={() => {
                setMode('attendance');
                setMsg(null);
                setErr(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-[#E85D4A] px-3 py-1.5 text-xs font-semibold hover:bg-[#D94E3B]"
            >
              <CalendarCheck2 size={13} /> Mark attendance
            </button>
          </>
        )}
        <button
          type="button"
          onClick={() => {
            setMode('audit');
            setMsg(null);
            setErr(null);
          }}
          className="inline-flex items-center gap-1.5 rounded-full bg-white/12 px-3 py-1.5 text-xs font-medium hover:bg-white/20"
        >
          <ClipboardCheck size={13} /> Day-wise audit ({auditLog.length})
        </button>
      </div>

      {mode && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl bg-white p-5 text-stone-900 shadow-2xl">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-semibold">
                {mode === 'assign' && 'Assign task to worker'}
                {mode === 'reallocate' && 'Reallocate worker (change site & job)'}
                {mode === 'attendance' && 'Mark daily attendance'}
                {mode === 'audit' && 'Day-wise attendance & task audit'}
              </h3>
              <button
                type="button"
                aria-label="Close"
                onClick={() => setMode(null)}
                className="rounded-full p-1 hover:bg-stone-100"
              >
                <X size={16} />
              </button>
            </div>

            {mode !== 'audit' ? (
              <div className="space-y-3 text-sm">
                {workers.length === 0 ? (
                  <p className="rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-900">
                    No workers added yet. Use Add worker first.
                  </p>
                ) : (
                  <>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-stone-600">Worker</label>
                      <select
                        value={activeWorkerId}
                        onChange={(e) => setWorkerId(e.target.value)}
                        className="w-full rounded-xl border border-stone-300 px-3 py-2"
                      >
                        {workers.map((w) => (
                          <option key={w.id} value={w.id}>
                            {w.name}
                            {w.trade ? ` (${w.trade})` : ''}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="mb-1 block text-xs font-medium text-stone-600">Date</label>
                        <input
                          type="date"
                          value={onDate}
                          onChange={(e) => setOnDate(e.target.value)}
                          className="w-full rounded-xl border border-stone-300 px-3 py-2"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs font-medium text-stone-600">Shift</label>
                        <select
                          value={shift}
                          onChange={(e) => setShift(e.target.value as Shift)}
                          className="w-full rounded-xl border border-stone-300 px-3 py-2"
                        >
                          <option value="FULL">FULL</option>
                          <option value="AM">AM</option>
                          <option value="PM">PM</option>
                        </select>
                      </div>
                    </div>
                    {mode === 'reallocate' ? (
                      <>
                        <div>
                          <label className="mb-1 block text-xs font-medium text-stone-600">New site</label>
                          <select
                            value={activeSiteId}
                            onChange={(e) => setSiteId(e.target.value)}
                            className="w-full rounded-xl border border-stone-300 px-3 py-2"
                          >
                            {sites.length === 0 ? (
                              <option value="">No sites found</option>
                            ) : (
                              sites.map((s) => (
                                <option key={s.id} value={s.id}>
                                  {s.name}
                                </option>
                              ))
                            )}
                          </select>
                        </div>
                        <div>
                          <div className="mb-1 flex items-center justify-between">
                            <label className="block text-xs font-medium text-stone-600">New job / task (optional)</label>
                            <button
                              type="button"
                              onClick={() => setShowNewTask((v) => !v)}
                              className="text-xs font-semibold text-[#E85D4A] hover:underline"
                            >
                              {showNewTask ? 'Cancel' : '+ New task'}
                            </button>
                          </div>
                          {showNewTask && (
                            <div className="mb-2 space-y-2 rounded-xl border border-stone-200 bg-stone-50 p-3">
                              <input
                                type="text"
                                value={newTaskName}
                                onChange={(e) => setNewTaskName(e.target.value)}
                                placeholder="e.g. Slab Reinforcement — Wing B"
                                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-900 outline-none focus:border-[#E85D4A]"
                              />
                              <button
                                type="button"
                                disabled={creatingTask || !newTaskName.trim() || !activeSiteId}
                                onClick={() => void createQuickTask()}
                                className="w-full rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
                              >
                                {creatingTask ? 'Creating task...' : 'Create task'}
                              </button>
                            </div>
                          )}
                          <select
                            value={taskId}
                            onChange={(e) => setTaskId(e.target.value)}
                            className="w-full rounded-xl border border-stone-300 px-3 py-2"
                          >
                            <option value="">Keep unassigned / decide later</option>
                            {tasks
                              .filter((tk) => !tk.site_id || tk.site_id === activeSiteId)
                              .map((tk) => (
                                <option key={tk.id} value={tk.id}>
                                  {tk.name}
                                </option>
                              ))}
                          </select>
                        </div>
                      </>
                    ) : mode === 'assign' ? (
                      <div>
                        <div className="mb-1 flex items-center justify-between">
                          <label className="block text-xs font-medium text-stone-600">Task / work order</label>
                          <button
                            type="button"
                            onClick={() => setShowNewTask((v) => !v)}
                            className="text-xs font-semibold text-[#E85D4A] hover:underline"
                          >
                            {showNewTask ? 'Cancel' : '+ New task'}
                          </button>
                        </div>

                        {(showNewTask || tasks.length === 0) && (
                          <div className="mb-2 space-y-2 rounded-xl border border-stone-200 bg-stone-50 p-3">
                            <input
                              type="text"
                              value={newTaskName}
                              onChange={(e) => setNewTaskName(e.target.value)}
                              placeholder="e.g. Column Shuttering — Floor 2"
                              className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-900 outline-none focus:border-[#E85D4A]"
                            />
                            <div className="grid grid-cols-3 gap-2">
                              <select
                                value={newTaskSiteId || activeSiteId || sites[0]?.id || ''}
                                onChange={(e) => setNewTaskSiteId(e.target.value)}
                                className="col-span-2 rounded-lg border border-stone-300 bg-white px-2 py-1.5 text-xs text-stone-900"
                              >
                                {sites.length === 0 ? (
                                  <option value="">No sites</option>
                                ) : (
                                  sites.map((s) => (
                                    <option key={s.id} value={s.id}>{s.name}</option>
                                  ))
                                )}
                              </select>
                              <input
                                type="number"
                                min={1}
                                value={newTaskDays}
                                onChange={(e) => setNewTaskDays(e.target.value)}
                                placeholder="Days"
                                title="Duration (days)"
                                className="rounded-lg border border-stone-300 bg-white px-2 py-1.5 text-xs text-stone-900"
                              />
                            </div>
                            <button
                              type="button"
                              disabled={creatingTask || !newTaskName.trim() || sites.length === 0}
                              onClick={() => void createQuickTask()}
                              className="w-full rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
                            >
                              {creatingTask ? 'Creating task...' : 'Create task'}
                            </button>
                          </div>
                        )}

                        {tasks.length > 0 && (
                          <select
                            value={activeTaskId}
                            onChange={(e) => setTaskId(e.target.value)}
                            className="w-full rounded-xl border border-stone-300 px-3 py-2"
                          >
                            {tasks.map((tk) => (
                              <option key={tk.id} value={tk.id}>
                                {tk.name}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    ) : (
                      <>
                        <div>
                          <label className="mb-1 block text-xs font-medium text-stone-600">Site</label>
                          <select
                            value={activeSiteId}
                            onChange={(e) => setSiteId(e.target.value)}
                            className="w-full rounded-xl border border-stone-300 px-3 py-2"
                          >
                            {sites.length === 0 ? (
                              <option value="">No sites found</option>
                            ) : (
                              sites.map((s) => (
                                <option key={s.id} value={s.id}>
                                  {s.name}
                                </option>
                              ))
                            )}
                          </select>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <label className="mb-1 block text-xs font-medium text-stone-600">Hours</label>
                            <input
                              type="number"
                              min={0}
                              max={24}
                              step="0.5"
                              value={hours}
                              onChange={(e) => setHours(e.target.value)}
                              className="w-full rounded-xl border border-stone-300 px-3 py-2 num"
                            />
                          </div>
                          <div>
                            <label className="mb-1 block text-xs font-medium text-stone-600">Overtime (h)</label>
                            <input
                              type="number"
                              min={0}
                              max={24}
                              step="0.5"
                              value={otHours}
                              onChange={(e) => setOtHours(e.target.value)}
                              className="w-full rounded-xl border border-stone-300 px-3 py-2 num"
                            />
                          </div>
                        </div>
                      </>
                    )}
                  </>
                )}
                {err && <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">{err}</p>}
                {msg && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{msg}</p>}
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setMode(null)}
                    className="rounded-full border border-stone-300 px-4 py-1.5 text-xs"
                  >
                    Close
                  </button>
                  <button
                    type="button"
                    disabled={busy || workers.length === 0 || (mode === 'assign' && tasks.length === 0) || (mode === 'reallocate' && sites.length === 0)}
                    onClick={() => void (mode === 'assign' ? submitAssign() : mode === 'reallocate' ? submitReallocate() : submitAttendance())}
                    className="rounded-full bg-[#E85D4A] px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                  >
                    {busy ? 'Saving...' : mode === 'reallocate' ? 'Reallocate' : 'Save'}
                  </button>
                </div>
              </div>
            ) : (
              <div className="max-h-72 space-y-2 overflow-y-auto text-xs">
                {loadingAudit ? (
                  <p className="rounded-xl bg-stone-100 p-3 text-stone-600">Loading recorded entries...</p>
                ) : auditLog.length === 0 ? (
                  <p className="rounded-xl bg-stone-100 p-3 text-stone-600">
                    No attendance or assignment entries recorded yet. Use Mark attendance or Assign task to create entries.
                  </p>
                ) : (
                  auditLog.map((entry) => (
                    <div
                      key={entry.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-stone-200 px-3 py-2"
                    >
                      <div>
                        <div className="font-semibold text-stone-900">{entry.workerName}</div>
                        <div className="text-stone-500">
                          {entry.date}
                          {entry.detail ? ` · ${entry.detail}` : ''}
                        </div>
                      </div>
                      <span className="shrink-0 rounded-full bg-[#E85D4A]/15 px-2.5 py-0.5 font-semibold text-[#E85D4A]">
                        {entry.status}
                      </span>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
