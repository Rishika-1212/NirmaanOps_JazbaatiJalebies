'use client';

import { useApi } from '@/lib/api/hooks';
import type { FormulaTrace } from '@/lib/api/types';
import { formatValue } from '@/lib/format';
import { useT } from './context';
import { AsOf, Loaded, Money, NotAvailable, Overlay } from './ui_compat';

function Value({ value, unit }: { value: number | string | null; unit: string | null }) {
  if (unit === 'INR' && typeof value !== 'string') return <Money value={value} />;
  if (value === null) return <NotAvailable />;
  if (typeof value === 'string') return <span className="num">{value}</span>;
  const shown = formatValue(value, unit ?? 'COUNT');
  return <span className="num">{shown.text}{shown.unit && ` ${shown.unit}`}</span>;
}

/** Shows the stored `formula_trace_json` as it is. Nothing is recalculated here. */
export default function ShowMyMathDrawer({ traceId, onClose }: { traceId: string; onClose: () => void }) {
  const { t } = useT();
  const query = useApi<FormulaTrace>('traces', `/traces/${encodeURIComponent(traceId)}`);
  return (
    <Overlay kind="drawer" title={t('Show my math')} onClose={onClose}>
      <div className="min-h-96">
        <Loaded query={query}>
          {({ title, as_of: asOf, formula_trace_json: trace }) => (
            <div className="space-y-6">
              <div>
                <h3 className="text-base font-medium">{title}</h3>
                <AsOf at={asOf} />
                <p className="num mt-3 overflow-x-auto rounded-xl bg-obsidian p-4 text-[13px] leading-relaxed text-white">{trace.formula}</p>
              </div>
              <section>
                <h4 className="mb-1 text-sm font-medium">{t('Inputs')}</h4>
                <ul className="divide-y divide-(--line) border-y border-(--line) text-sm">
                  {trace.inputs.map((input, index) => (
                    <li key={index} className="flex justify-between gap-4 py-2.5">
                      <span>{input.label}<span className="block text-xs opacity-80">{input.source ?? t('source not recorded')} · <AsOf at={input.as_of} /></span></span>
                      <span className="text-right"><Value value={input.value} unit={input.unit} /></span>
                    </li>
                  ))}
                </ul>
              </section>
              <section>
                <h4 className="mb-1 text-sm font-medium">{t('Steps')}</h4>
                <ol className="space-y-2 text-sm">
                  {trace.steps.map((step, index) => (
                    <li key={index} className="rounded-xl bg-current/5 p-3">
                      <div className="flex justify-between gap-4"><span>{step.label}</span><Value value={step.result} unit={step.unit} /></div>
                      <p className="num mt-1 overflow-x-auto text-xs opacity-85">{step.expression}</p>
                    </li>
                  ))}
                </ol>
              </section>
              <p className="flex items-baseline justify-between gap-4 border-t border-(--line) pt-4 text-lg">
                <span>{trace.result.label}</span><Value value={trace.result.value} unit={trace.result.unit} />
              </p>
            </div>
          )}
        </Loaded>
      </div>
    </Overlay>
  );
}
