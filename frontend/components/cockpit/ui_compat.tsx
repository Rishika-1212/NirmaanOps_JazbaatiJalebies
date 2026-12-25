'use client';

/**
 * Local stand-ins for `components/ui/*`. Every cockpit file imports primitives
 * from here, so the integration step is to re-point this one module.
 */
import { AlertTriangle, ArrowUpRight, Sigma, X } from 'lucide-react';
import Link from 'next/link';
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { useCanSeeMoney, useMe } from '@/lib/api/hooks';
import { canViewFinance } from '@/lib/rbac';
import type { Metric } from '@/lib/api/types';
import { formatDateTime, formatInr, formatMoment, formatNumber, formatValue } from '@/lib/format';
import { useCockpit, useErrorText, useT } from './context';

const cx = (...parts: Array<string | false | null | undefined>): string => parts.filter(Boolean).join(' ');

/* Buttons ------------------------------------------------------------------- */

const BUTTON = {
  primary: 'bg-(--accent) text-white hover:brightness-95',
  dark: 'bg-obsidian text-white hover:bg-obsidian-2',
  light: 'bg-white text-obsidian hover:bg-white/90',
  outline: 'border border-current/25 hover:bg-current/5',
  quiet: 'hover:bg-current/8',
} as const;

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  look?: keyof typeof BUTTON;
  pending?: boolean;
  small?: boolean;
}
export function Button({ look = 'outline', pending = false, small = false, className, disabled, children, ...rest }: ButtonProps) {
  return (
    <button type="button" {...rest} disabled={disabled || pending} aria-busy={pending || undefined}
      className={cx('inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-full font-medium transition-[filter,background-color,opacity] disabled:opacity-45', small ? 'min-h-8 px-3 text-[13px]' : 'min-h-10 px-4 text-sm', BUTTON[look], pending && 'animate-pulse', className)}>
      {children}
    </button>
  );
}

export function IconButton({ label, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button type="button" aria-label={label} title={label} {...rest} className={cx('grid size-10 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-45', className ?? 'hover:bg-current/10')}>
      {children}
    </button>
  );
}

/* Panels -------------------------------------------------------------------- */

const TONE = {
  kpi: 'bg-(--kpi) text-white backdrop-blur-md',
  obsidian: 'bg-(--panel) text-white [--surface:var(--panel)]',
  paper: 'bg-(--bezel) text-(--ink) border border-(--line) [--surface:var(--bezel)]',
} as const;

export interface PanelProps {
  title?: ReactNode;
  tone?: keyof typeof TONE;
  /** Fixed height in pixels: content scrolls inside and the page never jumps. */
  height?: number;
  action?: ReactNode;
  href?: string;
  className?: string;
  children: ReactNode;
}
export function Panel({ title, tone = 'obsidian', height, action, href, className, children }: PanelProps) {
  const { t } = useT();
  const id = useId();
  return (
    <section aria-labelledby={title ? id : undefined} style={height ? { height } : undefined} className={cx('flex min-w-0 flex-col rounded-[20px] p-4', TONE[tone], className)}>
      {(title || action || href) && (
        <header className="mb-3 flex shrink-0 flex-wrap items-center justify-between gap-2">
          <h2 id={id} className="text-[17px] font-normal tracking-[-0.01em]">{title}</h2>
          <div className="flex items-center gap-2">
            {action}
            {href && <Link href={href} aria-label={t('Open')} className="grid size-7 place-items-center rounded-full bg-obsidian text-white"><ArrowUpRight size={15} /></Link>}
          </div>
        </header>
      )}
      <div className="min-h-0 flex-1 overflow-auto">{children}</div>
    </section>
  );
}

export function PageTitle({ title, actions, children }: { title: string; actions?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-5 flex min-h-14 flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="text-[30px] font-light leading-tight tracking-[-0.025em] sm:text-[36px]">{title}</h1>
        {children && <div className="text-sm text-(--ink-soft)">{children}</div>}
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}</div>
    </div>
  );
}

/* Loading, failure, nothing ------------------------------------------------- */

export function Skeleton({ className }: { className?: string }) {
  return (
    <span aria-hidden className={cx('relative block overflow-hidden rounded-lg bg-current/8', className)}>
      <span className="absolute inset-0 animate-shimmer bg-linear-to-r from-transparent via-current/12 to-transparent" />
    </span>
  );
}

/** Fills its panel exactly, whatever height the panel was given. */
export function SkeletonRows() {
  const { t } = useT();
  return (
    <div role="status" className="flex h-full flex-col gap-2 overflow-hidden">
      <span className="sr-only">{t('Loading')}</span>
      {Array.from({ length: 5 }, (_, index) => <Skeleton key={index} className="min-h-4 flex-1" />)}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="grid h-full min-h-16 place-content-center px-4 text-center text-sm opacity-80">{children}</p>;
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useT();
  const errorText = useErrorText();
  return (
    <div role="alert" className="grid h-full place-content-center justify-items-center gap-2 text-center text-sm">
      <p>{errorText(error)}</p>
      <Button small onClick={onRetry}>{t('Try again')}</Button>
    </div>
  );
}

/** Keeps showing the last good data if a refresh fails. */
export function Loaded<T>({ query, children }: { query: UseQueryResult<T, Error>; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  return <SkeletonRows />;
}

/* Figures ------------------------------------------------------------------- */

export function AsOf({ at, className }: { at: string | null | undefined; className?: string }) {
  const { t, locale } = useT();
  const text = formatMoment(at, locale);
  return (
    <time dateTime={at ?? undefined} title={formatDateTime(at, locale) ?? undefined} className={cx('text-xs opacity-80', className)}>
      {text ? t('as of {time}', { time: text }) : t('time not available')}
    </time>
  );
}

export function MathButton({ traceId }: { traceId: string | null | undefined }) {
  const { t } = useT();
  const { open } = useCockpit();
  if (!traceId) return null;
  return (
    <IconButton label={t('Show my math')} onClick={() => open({ kind: 'math', traceId })} className="size-6! hover:bg-current/15">
      <Sigma size={14} />
    </IconButton>
  );
}

/** Rupees for roles that may see them; the word "hidden" for the rest. */
export function Money({ value, compact = false, signed = false }: { value: number | null | undefined; compact?: boolean; signed?: boolean }) {
  const { t } = useT();
  const allowed = useCanSeeMoney();
  if (!allowed) return <span className="font-sans text-[0.85em] opacity-80">{t('hidden for your role')}</span>;
  if (value === null || value === undefined) return <NotAvailable />;
  return <span className="num">{signed && value > 0 ? '+' : ''}{formatInr(value, compact)}</span>;
}

export function NotAvailable() {
  const { t } = useT();
  return <span className="font-sans text-[0.85em] opacity-80">{t('not available')}</span>;
}

export function Quantity({ value, unit }: { value: number | null | undefined; unit?: string | null }) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return <NotAvailable />;
  return <span className="num whitespace-nowrap">{formatNumber(Number(value))}{unit ? <span className="font-sans opacity-85"> {unit}</span> : null}</span>;
}

export function MetricValue({ metric, compact = true }: { metric: Metric | null | undefined; compact?: boolean }) {
  const { t } = useT();
  if (metric?.unit === 'INR') return <Money value={metric.value} compact={compact} />;
  if (!metric || metric.value === null) return <NotAvailable />;
  const { text, unit } = formatValue(metric.value, metric.unit, compact);
  return <span className="num">{text}{unit && <span className="font-sans text-[0.6em] opacity-85"> {unit === 'days' ? t('days') : unit}</span>}</span>;
}

/** A headline number with its label, time and working. */
export function Figure({ metric, label, size = 'text-2xl' }: { metric: Metric | null | undefined; label?: string; size?: string }) {
  return (
    <div className="min-w-0">
      <p className={cx('flex flex-wrap items-baseline gap-x-2 leading-tight', metric?.value === null || !metric ? 'text-lg' : size)}>
        <MetricValue metric={metric} />
        {label && <span className="text-sm opacity-90">{label}</span>}
        {typeof metric?.delta_pct === 'number' && <span className="num text-xs text-green-300">{metric.delta_pct > 0 ? '+' : ''}{formatNumber(metric.delta_pct)}%</span>}
        <MathButton traceId={metric?.trace_id} />
      </p>
      <AsOf at={metric?.as_of} />
    </div>
  );
}

/* Status -------------------------------------------------------------------- */

export type Tone = 'good' | 'warn' | 'bad' | 'plain';
const DOT: Record<Tone, string> = { good: 'bg-emerald', warn: 'bg-amber', bad: 'bg-crimson', plain: 'bg-current/50' };
const TINT: Record<Tone, string> = { good: 'bg-emerald/18', warn: 'bg-amber/20', bad: 'bg-crimson/20', plain: 'bg-current/10' };

export function StatusPill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={cx('inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[13px]', TINT[tone])}>
      <span aria-hidden className={cx('h-2 w-3 rounded-full', DOT[tone])} />{children}
    </span>
  );
}

export function Badge({ children }: { children: ReactNode }) {
  return <span className="whitespace-nowrap rounded-md border border-current/25 px-1.5 py-0.5 text-xs">{children}</span>;
}

/* Forms --------------------------------------------------------------------- */

const CONTROL = 'min-h-10 w-full rounded-xl border border-current/25 bg-transparent px-3 text-sm placeholder:text-current/60';

export function Labelled({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs opacity-80">{hint}</span>}
    </label>
  );
}
export const TextInput = ({ className, ...rest }: InputHTMLAttributes<HTMLInputElement>) => <input {...rest} className={cx(CONTROL, className)} />;
export const TextArea = ({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea rows={3} {...rest} className={cx(CONTROL, 'py-2', className)} />;
export const Select = ({ className, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) => <select {...rest} className={cx(CONTROL, '[&>option]:text-obsidian', className)} />;

export function Switch({ label, checked, onChange, disabled }: { label: string; checked: boolean; onChange: (next: boolean) => void; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)} className="flex min-h-11 w-full items-center justify-between gap-3 text-left text-sm disabled:opacity-50">
      {label}
      <span aria-hidden className={cx('flex h-6 w-11 shrink-0 rounded-full p-0.5 transition-colors', checked ? 'bg-(--accent)' : 'bg-current/25')}>
        <span className={cx('size-5 rounded-full bg-white transition-transform', checked && 'translate-x-5')} />
      </span>
    </button>
  );
}

export function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: ReadonlyArray<{ value: T; label: string }>; onChange: (next: T) => void }) {
  return (
    <div role="group" aria-label={label} className="flex max-w-full overflow-x-auto rounded-full border border-current/15 p-0.5">
      {options.map((option) => (
        <button key={option.value} type="button" aria-pressed={value === option.value} onClick={() => onChange(option.value)}
          className={cx('min-h-8 whitespace-nowrap rounded-full px-3 text-[13px]', value === option.value ? 'bg-current/18 font-medium' : 'opacity-85 hover:opacity-100')}>
          {option.label}
        </button>
      ))}
    </div>
  );
}

/* Table --------------------------------------------------------------------- */

export interface Column<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  numeric?: boolean;
}
export function DataTable<T>({
  caption,
  columns,
  rows,
  rowKey,
  empty,
  stickyFirstCol = false,
}: {
  caption: string;
  columns: ReadonlyArray<Column<T>>;
  rows: readonly T[];
  rowKey: (row: T) => string;
  empty: string;
  stickyFirstCol?: boolean;
}) {
  if (rows.length === 0) return <Empty>{empty}</Empty>;
  return (
    <div className={cx('w-full overflow-x-auto scroll-smooth', stickyFirstCol && 'sticky-first-col')}>
    <table className="w-full min-w-max border-collapse text-left text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr>
          {columns.map((column, idx) => (
            <th
              key={column.key}
              scope="col"
              className={cx(
                'sticky top-0 whitespace-nowrap bg-(--surface,transparent) px-2 pb-2 text-xs font-medium uppercase tracking-wide first:pl-2',
                stickyFirstCol && idx === 0 ? 'left-0 z-20 pr-4' : 'z-10',
                column.numeric && 'text-right',
              )}
            >
              <span className="opacity-80">{column.header}</span>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={rowKey(row)} className="border-t border-current/12">
            {columns.map((column, idx) => (
              <td
                key={column.key}
                className={cx(
                  'px-2 py-2 align-middle first:pl-2',
                  stickyFirstCol && idx === 0 && 'sticky left-0 z-10 bg-(--surface,transparent) pr-4',
                  column.numeric && 'text-right',
                )}
              >
                {column.render(row)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}

/* Overlays ------------------------------------------------------------------ */

/** Native dialog: focus trap, Escape and background inertness come with it. */
export function Overlay({ kind, title, onClose, wide = false, children, footer }: { kind: 'drawer' | 'modal'; title: string; onClose: () => void; wide?: boolean; children: ReactNode; footer?: ReactNode }) {
  const { t } = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog
      ref={dialog} aria-labelledby={id}
      onCancel={(event) => { if (event.target === event.currentTarget) { event.preventDefault(); onClose(); } }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}
      className={cx('overlay bg-(--bezel) text-(--ink) shadow-2xl', kind === 'drawer'
        ? 'drawer m-0 ml-auto h-dvh max-h-none w-[min(100vw,30rem)] max-w-none sm:rounded-l-[24px]'
        : cx('modal m-auto max-h-[88dvh] rounded-[24px]', wide ? 'w-[min(94vw,52rem)]' : 'w-[min(94vw,30rem)]'))}
    >
      <div className={cx('flex flex-col', kind === 'drawer' ? 'h-full' : 'max-h-[88dvh]')}>
        <header className="flex shrink-0 items-center justify-between gap-3 px-5 pb-2 pt-4">
          <h2 id={id} className="text-xl font-normal tracking-[-0.01em]">{title}</h2>
          <IconButton label={t('Close')} onClick={onClose}><X size={18} /></IconButton>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5">{children}</div>
        {footer && <footer className="flex shrink-0 flex-wrap justify-end gap-2 border-t border-(--line) px-5 py-3">{footer}</footer>}
      </div>
    </dialog>
  );
}

export function Warning({ children }: { children: ReactNode }) {
  return <div role="alert" className="flex items-start gap-2 rounded-xl bg-amber/18 px-3 py-2.5 text-sm"><AlertTriangle size={18} className="mt-0.5 shrink-0 text-amber" /><div>{children}</div></div>;
}

/** Shown to roles that may not open a screen about finance/cash. */
export function MoneyGate({ children }: { children: ReactNode }) {
  const { t } = useT();
  const allowed = canViewFinance(useMe().data?.role);
  if (allowed) return <>{children}</>;
  return <Panel tone="paper" height={220}><Empty>{t('This screen is not part of your role.')}</Empty></Panel>;
}
