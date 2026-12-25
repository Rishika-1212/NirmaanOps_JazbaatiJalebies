'use client';

import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { apiRequest } from '@/lib/api/client';
import { useAction, useApi, useMe } from '@/lib/api/hooks';
import type { Assumption, AssumptionPreview, AssumptionSet } from '@/lib/api/types';
import { formatNumber } from '@/lib/format';
import { useDebounced } from '@/lib/useDebounced';
import { canViewSection } from '@/lib/rbac';
import { useCockpit, useErrorText, useT } from './context';
import { AsOf, Badge, Button, Empty, Loaded, MetricValue, SkeletonRows } from './ui_compat';

const PREVIEW_DEBOUNCE_MS = 150;
const TOPICS = ['assumptions', 'overview', 'cash', 'workforce'];

const ORIGIN = { SHEET: 'From Sheet', ASSUMED: 'Assumed Default', OWNER: 'Saved by Owner' } as const;
export function OriginBadge({ origin }: { origin: keyof typeof ORIGIN }) {
  const { t } = useT();
  return <Badge>[{t(ORIGIN[origin])}]</Badge>;
}

const inForce = (item: Assumption): number => item.saved_value ?? item.default_value;

/** Sliders preview; only the Owner's Save changes what everyone else sees. */
export function AssumptionsPanel() {
  const role = useMe().data?.role;
  if (!canViewSection(role, 'assumptions')) return null;
  return <AssumptionsPanelInner />;
}

function AssumptionsPanelInner() {
  const query = useApi<AssumptionSet>('assumptions', '/assumptions');
  return (
    <div className="min-h-96">
      <Loaded query={query}>{(set) => <Editor key={set.version} set={set} />}</Loaded>
    </div>
  );
}

function Editor({ set }: { set: AssumptionSet }) {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const role = useMe().data?.role;
  const [changes, setChanges] = useState<Record<string, number>>({});
  const settled = useDebounced(changes, PREVIEW_DEBOUNCE_MS);
  const dirty = Object.keys(changes).length > 0;
  const save = useAction(TOPICS);
  const preview = useQuery<AssumptionPreview, Error>({
    queryKey: ['assumption_preview', set.version, settled],
    // The signal drops an answer that a newer slider position has overtaken.
    queryFn: ({ signal }) => apiRequest<AssumptionPreview>('/assumptions/preview', { method: 'POST', body: { values: settled }, signal }),
    enabled: Object.keys(settled).length > 0,
    placeholderData: keepPreviousData,
  });

  const move = (item: Assumption, value: number): void => {
    setChanges((current) => {
      const rest = { ...current };
      if (value === inForce(item)) {
        delete rest[item.key];
        return rest;
      }
      rest[item.key] = value;
      return rest;
    });
  };

  return (
    <div className="space-y-5">
      <AsOf at={set.as_of} />
      {set.items.length === 0 && <Empty>{t('No assumptions are in use.')}</Empty>}
      <ul className="space-y-5">
        {set.items.map((item) => {
          const value = changes[item.key] ?? inForce(item);
          const changed = item.key in changes;
          return (
            <li key={item.key}>
              <label className="block text-sm">
                <span className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium">{item.label} <OriginBadge origin={item.origin} /></span>
                  <output className="num text-base">{formatNumber(value)} <span className="font-sans text-xs">{item.unit}</span></output>
                </span>
                <input type="range" min={item.min} max={item.max} step={item.step} value={value} onChange={(event) => move(item, Number(event.target.value))} className="mt-2 h-6 w-full accent-(--accent)" />
              </label>
              <p className="flex min-h-6 flex-wrap items-center justify-between gap-2 text-xs opacity-85">
                <span>{item.saved_value === null ? t('Default in use: {value}', { value: formatNumber(item.default_value) }) : t('Saved: {saved} · default: {value}', { saved: formatNumber(item.saved_value), value: formatNumber(item.default_value) })}</span>
                {changed && <button type="button" className="underline underline-offset-2" onClick={() => move(item, inForce(item))}>{t('Undo')}</button>}
              </p>
            </li>
          );
        })}
      </ul>
      <section aria-live="polite" className="min-h-40 rounded-2xl bg-obsidian p-4 text-sm text-white">
        <h3 className="mb-2 font-medium">{t('Preview, not saved')}</h3>
        {!dirty && <p className="opacity-85">{t('Move a slider to see what would change.')}</p>}
        {dirty && preview.isError && <p role="alert">{errorText(preview.error)}</p>}
        {dirty && !preview.data && !preview.isError && <div className="h-24"><SkeletonRows /></div>}
        {dirty && preview.data && !preview.isError && (
          <ul className={`space-y-2 transition-opacity ${preview.isPlaceholderData || settled !== changes ? 'opacity-60' : ''}`}>
            {preview.data.effects.map((effect) => (
              <li key={effect.label} className="flex flex-wrap justify-between gap-x-4">
                <span>{effect.label}</span>
                <span><MetricValue compact={false} metric={{ value: effect.before, unit: effect.unit, as_of: null }} /> → <strong className="font-medium"><MetricValue compact={false} metric={{ value: effect.after, unit: effect.unit, as_of: null }} /></strong></span>
              </li>
            ))}
            <li><AsOf at={preview.data.as_of} /></li>
          </ul>
        )}
      </section>
      <div className="flex flex-wrap items-center justify-end gap-2">
        {role !== 'OWNER' && <p className="mr-auto text-xs opacity-85">{t('Only the Owner can save these for everyone.')}</p>}
        <Button disabled={!dirty} onClick={() => setChanges({})}>{t('Reset')}</Button>
        {role === 'OWNER' && (
          <Button look="primary" disabled={!dirty} pending={save.isPending} onClick={() => save.mutate({ path: '/assumptions', method: 'PUT', body: { values: changes, expected_version: set.version } }, {
            onSuccess: () => notify('ok', t('Saved for everyone.')),
            onError: (error) => notify('problem', errorText(error)),
          })}>{t('Save for everyone')}</Button>
        )}
      </div>
    </div>
  );
}
