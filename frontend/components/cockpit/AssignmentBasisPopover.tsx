'use client';

import { useId, useRef, useState } from 'react';
import { useApi } from '@/lib/api/hooks';
import type { AssignmentBasis } from '@/lib/api/types';
import { formatNumber } from '@/lib/format';
import { OriginBadge } from './AssumptionsPanel';
import { useT } from './context';
import { AsOf, Button, Loaded, NotAvailable } from './ui_compat';

const WIDTH = 360;
const HEIGHT = 440;

/** Why this person: who was ruled out at each step, then how the rest scored. */
export default function AssignmentBasisPopover({ assignmentId, workerName }: { assignmentId: string; workerName: string }) {
  const { t } = useT();
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState({ left: 0, top: 0 });
  const query = useApi<AssignmentBasis>('workforce', `/assignments/${encodeURIComponent(assignmentId)}/basis`, { enabled: open });

  const position = (): void => {
    const box = button.current?.getBoundingClientRect();
    if (!box) return;
    const width = Math.min(WIDTH, window.innerWidth - 16);
    setPlace({
      left: Math.max(8, Math.min(box.left, window.innerWidth - width - 8)),
      top: Math.max(8, Math.min(box.bottom + 6, window.innerHeight - HEIGHT - 8)),
    });
  };

  return (
    <>
      <button ref={button} type="button" popoverTarget={id} onClick={position} className="inline-flex min-h-8 items-center rounded-full border border-current/25 px-3 text-[13px] hover:bg-current/8">{t('Why?')}</button>
      <div
        id={id} popover="auto" role="dialog" aria-label={t('Why {name}', { name: workerName })}
        onToggle={(event) => setOpen(event.newState === 'open')}
        style={{ ...place, width: `min(${WIDTH}px, calc(100vw - 16px))`, height: `min(${HEIGHT}px, calc(100dvh - 16px))` }}
        className="fixed m-0 overflow-y-auto rounded-[20px] border border-(--line) bg-(--bezel) p-4 text-left text-sm text-(--ink) shadow-2xl"
      >
        <div className="mb-3 flex items-center justify-between gap-2">
          <h3 className="text-base font-medium">{t('Why {name}', { name: workerName })}</h3>
          <Button small popoverTarget={id} popoverTargetAction="hide">{t('Close')}</Button>
        </div>
        <Loaded query={query}>
          {(basis) => {
            const most = Math.max(1, ...basis.funnel.map((step) => step.remaining));
            return (
              <div className="space-y-4">
                <ol className="space-y-2">
                  {basis.funnel.map((step) => (
                    <li key={step.label}>
                      <div className="flex justify-between gap-3"><span>{step.label}</span><span className="num">{step.remaining}</span></div>
                      <span aria-hidden className="mt-1 block h-1.5 rounded-full bg-current/10"><span className="block h-full rounded-full bg-(--accent)" style={{ width: `${(step.remaining / most) * 100}%` }} /></span>
                      {step.reason && <p className="mt-0.5 text-xs opacity-80">{step.reason}</p>}
                    </li>
                  ))}
                </ol>
                <table className="w-full text-left">
                  <thead className="text-xs opacity-80"><tr><th className="font-medium">{t('Score')}</th><th className="text-right font-medium">{t('Weight')}</th><th className="text-right font-medium">{t('Points')}</th></tr></thead>
                  <tbody>
                    {basis.weights.map((row) => (
                      <tr key={row.label} className="border-t border-(--line)">
                        <td className="py-2">{row.label}<br /><OriginBadge origin={row.origin} /></td>
                        <td className="num text-right">{formatNumber(row.weight_percent)}%</td>
                        <td className="num text-right">{row.score === null ? <NotAvailable /> : formatNumber(row.score)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot><tr className="border-t border-(--line) font-medium"><td className="py-2" colSpan={2}>{t('Total')}</td><td className="num text-right">{basis.total_score === null ? <NotAvailable /> : formatNumber(basis.total_score)}</td></tr></tfoot>
                </table>
                <AsOf at={basis.as_of} />
              </div>
            );
          }}
        </Loaded>
      </div>
    </>
  );
}
