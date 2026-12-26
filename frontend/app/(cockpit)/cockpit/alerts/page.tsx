'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, RefreshCw } from 'lucide-react';
import { useCockpit, useErrorText, useT } from '@/components/cockpit/context';
import { ReadOnlyBadge } from '@/components/cockpit/ReadOnlyBadge';
import { Button, Empty, PageTitle, Panel, Segmented, SkeletonRows, StatusPill, Warning } from '@/components/cockpit/ui_compat';
import { apiRequest } from '@/lib/api/client';
import { useMe } from '@/lib/api/hooks';
import { formatDate, formatInr } from '@/lib/format';
import { newId } from '@/lib/offline/db';
import { canEdit, canViewFinance } from '@/lib/rbac';

interface ObligationItem {
  id: string;
  title?: string | null;
  description?: string | null;
  payee_name?: string | null;
  amount: number | string;
  paid_amount?: number | string | null;
  status: string;
  due_on?: string | null;
}

type ObligationFilter = 'ALL' | 'OPEN' | 'PAID';

export default function PaydayAlertsPage() {
  const { t, locale } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const role = useMe().data?.role;
  const seesFinance = canViewFinance(role);
  const editable = canEdit(role, 'cash');

  const [obligations, setObligations] = useState<ObligationItem[]>([]);
  const [filter, setFilter] = useState<ObligationFilter>('ALL');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadObligations = useCallback(async () => {
    if (!seesFinance) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<{ items?: ObligationItem[] } | ObligationItem[]>('/payment-obligations', {
        query: { limit: 50 },
      });
      setObligations(Array.isArray(res) ? res : res.items ?? []);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, [seesFinance, errorText]);

  useEffect(() => {
    void loadObligations();
  }, [loadObligations]);

  const markPaid = useCallback(async (ob: ObligationItem) => {
    const remaining = Number(ob.amount) - Number(ob.paid_amount ?? 0);
    if (!Number.isFinite(remaining) || remaining <= 0) return;
    setBusyId(ob.id);
    setError(null);
    try {
      const today = new Date().toISOString().slice(0, 10);
      await apiRequest(`/payment-obligations/${encodeURIComponent(ob.id)}/payments`, {
        method: 'POST',
        idempotencyKey: newId(),
        body: { amount: remaining.toFixed(2), paid_on: today },
      });
      setObligations((prev) =>
        prev.map((item) =>
          item.id === ob.id
            ? { ...item, paid_amount: item.amount, status: 'PAID' }
            : item,
        ),
      );
      notify('ok', t('Payment recorded.'));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyId(null);
    }
  }, [errorText, notify, t]);

  const visibleObligations = useMemo(() => {
    return obligations.filter((o) =>
      filter === 'ALL' ? true : filter === 'PAID' ? o.status === 'PAID' : o.status !== 'PAID',
    );
  }, [obligations, filter]);

  if (!seesFinance) {
    return (
      <Panel tone="paper" height={240}>
        <Empty>{t('This screen is not part of your role.')}</Empty>
      </Panel>
    );
  }

  return (
    <>
      <PageTitle
        title={t('Payday Alerts')}
        actions={
          <Button small look="dark" onClick={() => void loadObligations()} disabled={loading}>
            <RefreshCw size={14} />
            {t('Refresh')}
          </Button>
        }
      >
        {t('Track due payment obligations and record payouts cleanly.')}
      </PageTitle>

      {error && <div className="mb-3"><Warning>{error}</Warning></div>}

      <Panel
        title={t('Payment Obligations')}
        height={600}
        action={
          <div className="flex items-center gap-2">
            {!editable && <ReadOnlyBadge />}
            <Segmented
              label={t('Filter')}
              value={filter}
              onChange={setFilter}
              options={[
                { value: 'ALL', label: t('All') },
                { value: 'OPEN', label: t('Unpaid') },
                { value: 'PAID', label: t('Paid') },
              ]}
            />
          </div>
        }
      >
        {loading ? (
          <SkeletonRows />
        ) : visibleObligations.length === 0 ? (
          <Empty>{t('No obligations in this filter.')}</Empty>
        ) : (
          <ul className="space-y-2.5">
            {visibleObligations.map((ob) => {
              const isPaid = ob.status === 'PAID';
              const total = Number(ob.amount) || 0;
              const paid = Number(ob.paid_amount ?? 0) || 0;
              return (
                <li
                  key={ob.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-white/6 px-4 py-3 text-sm"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">
                      {ob.payee_name || ob.title || ob.description || `Obligation #${ob.id.slice(0, 8)}`}
                    </p>
                    <p className="mt-0.5 text-xs opacity-80">
                      <span className="num">{formatInr(total)}</span> · Paid:{' '}
                      <span className="num">{formatInr(paid)}</span>
                      {ob.due_on && ` · Due ${formatDate(ob.due_on, locale) ?? ob.due_on}`}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <StatusPill tone={isPaid ? 'good' : 'warn'}>
                      {isPaid ? <CheckCircle2 size={12} className="mr-1 inline" /> : null}
                      {t(isPaid ? 'Paid' : 'Unpaid')}
                    </StatusPill>
                    {editable && !isPaid && (
                      <Button
                        small
                        look="primary"
                        pending={busyId === ob.id}
                        onClick={() => void markPaid(ob)}
                      >
                        {t('Mark paid')}
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </>
  );
}
