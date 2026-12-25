'use client';

import { VoiceOrbOverlay } from '@/components/cockpit/VoiceOrbOverlay';
import { MotionConfig } from 'framer-motion';
import * as m from 'framer-motion/m';
import {
  BookOpenText, Bell, FileCheck2, FolderOpen, FolderSync, History, LogOut, MessageCircle, Mic, Moon, Search, Settings, ShoppingCart, Sun, UserRoundCog,
} from 'lucide-react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useState, type ReactNode } from 'react';
import { ApiError, safeHref } from '@/lib/api/client';
import { useApi, useMe, usePreferences } from '@/lib/api/hooks';
import { useIsLive, useRealtime } from '@/lib/api/realtime';
import type { InvariantReport, Locale, Notice, ReplayState, SiteSummary } from '@/lib/api/types';
import { signOut } from '@/lib/offline/sync';
import {
  canViewSection,
  defaultRouteForRole,
  isRouteAllowed,
  normalizeRole,
  redirectTargetForRole,
  visibleRoutes,
  type CockpitRoute,
} from '@/lib/rbac';
import { CockpitProvider, useCockpit, useErrorText, useT } from './context';
import { ROLE } from './labels';
import { Button, IconButton, Overlay, Skeleton } from './ui_compat';

const ShowMyMathDrawer = dynamic(() => import('./ShowMyMathDrawer'), { ssr: false });
const AssumptionsDrawer = dynamic(() => import('./AssumptionsDrawer'), { ssr: false });
const HelpBotDrawer = dynamic(() => import('./HelpBotDrawer'), { ssr: false });
const PreferencesModal = dynamic(() => import('./PreferencesModal'), { ssr: false });
const InvariantsDrawer = dynamic(() => import('./ShellDrawers').then((m) => m.InvariantsDrawer), { ssr: false });
const NoticesDrawer = dynamic(() => import('./ShellDrawers').then((m) => m.NoticesDrawer), { ssr: false });
/** Removed from production bundles: the condition is a build-time constant. */
const WhatsAppSimulatorDrawer = process.env.NODE_ENV === 'production'
  ? null
  : dynamic(() => import('./WhatsAppSimulatorDrawer'), { ssr: false });

const LANGUAGES: ReadonlyArray<{ id: Locale; label: string }> = [
  { id: 'en', label: 'EN' }, { id: 'mr', label: 'मराठी' }, { id: 'hi', label: 'हिं' },
];

const RAIL: ReadonlyArray<{ href: CockpitRoute; label: string; Icon: typeof FolderOpen }> = [
  { href: '/cockpit/cases', label: 'Cases', Icon: FolderOpen },
  { href: '/cockpit/ledger', label: 'Ledger', Icon: BookOpenText },
  { href: '/cockpit/procurement', label: 'Procurement', Icon: ShoppingCart },
  { href: '/cockpit/specs', label: 'Specs', Icon: FileCheck2 },
  { href: '/cockpit/tally', label: 'Tally', Icon: FolderSync },
  { href: '/cockpit/audit', label: 'Audit', Icon: History },
  { href: '/cockpit/settings', label: 'Settings', Icon: Settings },
];

export function CockpitShell({ children }: { children: ReactNode }) {
  return (
    <CockpitProvider>
      <MotionConfig reducedMotion="user"><Frame>{children}</Frame></MotionConfig>
    </CockpitProvider>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const me = useMe();
  const pathname = usePathname();
  const router = useRouter();
  const { preferences } = usePreferences();
  const { open } = useCockpit();
  const { t } = useT();
  useRealtime(me.data !== undefined);

  const allowed = me.data ? isRouteAllowed(me.data.role, pathname) : true;
  useEffect(() => {
    if (me.data && !allowed) {
      router.replace(redirectTargetForRole(me.data.role));
    }
  }, [me.data, allowed, router]);

  return (
    <div className="cockpit min-h-dvh bg-[#1b1c21] sm:p-3 lg:p-5" data-theme={preferences.theme} data-accent={preferences.accent} lang={preferences.locale} style={{ colorScheme: preferences.theme }}>
      <div className="mx-auto min-h-dvh max-w-[1680px] bg-(--shell) px-4 pb-28 pt-4 sm:min-h-[calc(100dvh-1.5rem)] sm:rounded-[24px] lg:min-h-[calc(100dvh-2.5rem)] lg:px-6">
        <TopBezel />
        <div className="lg:grid lg:grid-cols-[44px_minmax(0,1fr)] lg:gap-7">
          <Rail />
          <main className="min-w-0">
            {me.data ? (allowed ? children : <FirstLoad />) : me.isError ? <SignInNotice error={me.error} onRetry={() => void me.refetch()} /> : <FirstLoad />}
          </main>
          <VoiceOrbOverlay />
    </div>
      </div>
      <button type="button" onClick={() => open({ kind: 'help', voice: true })} aria-label={t('Ask by voice')} title={t('Ask by voice')}
        className="fixed bottom-6 right-6 z-20 grid size-16 place-items-center rounded-full text-white shadow-[0_12px_36px_rgb(242_78_91/0.45)] transition-transform hover:scale-105"
        style={{ background: 'radial-gradient(circle at 34% 26%, #ff97a0 0%, #f24e5b 46%, #c42f3f 100%)' }}>
        <Mic size={26} />
      </button>
      <Overlays />
      <Toasts />
    </div>
  );
}

function FirstLoad() {
  return (
    <div className="space-y-3">
      <Skeleton className="mb-5 h-14 w-72" />
      <div className="grid gap-3 md:grid-cols-2"><Skeleton className="h-56 rounded-[20px]" /><Skeleton className="h-56 rounded-[20px]" /></div>
      <Skeleton className="h-64 rounded-[20px]" />
    </div>
  );
}

function SignInNotice({ error, onRetry }: { error: Error; onRetry: () => void }) {
  const { t } = useT();
  const errorText = useErrorText();
  const signedOut = error instanceof ApiError && error.status === 401;
  return (
    <div role="alert" className="grid min-h-80 place-content-center justify-items-center gap-4 text-center">
      <p className="text-lg">{errorText(error)}</p>
      {signedOut
        ? <a href="/login" className="rounded-full bg-obsidian px-5 py-2.5 text-sm font-medium text-white">{t('Sign in')}</a>
        : <Button onClick={onRetry}>{t('Try again')}</Button>}
    </div>
  );
}

/* -------------------------------------------------------------------------- */

function Mark() {
  const me = useMe();
  const home = me.data ? defaultRouteForRole(me.data.role) : '/cockpit';
  return (
    <Link href={home} className="flex items-center gap-2.5 text-[21px] tracking-[-0.02em]">
      <svg viewBox="0 0 32 32" width="30" height="30" aria-hidden fill="currentColor"><path d="M2 3h13v8a5 5 0 0 1-5 5H2zM17 16h8a5 5 0 0 1 5 5v8H17zM17 3h13a13 13 0 0 1-13 12zM2 29a13 13 0 0 1 13-12v12z" /></svg>
      NirmaanOps
    </Link>
  );
}

function TopBezel() {
  const { t, locale } = useT();
  const pathname = usePathname();
  const { open, notify } = useCockpit();
  const errorText = useErrorText();
  const { preferences, update } = usePreferences();
  const me = useMe();
  const live = useIsLive();
  const sites = useApi<SiteSummary[] | { items: SiteSummary[] }>('sites', '/sites', { staleTime: 60_000 });
  const canSeeInvariants = canViewSection(me.data?.role, 'invariants');
  const invariants = useApi<InvariantReport>('invariants', '/invariants', { enabled: canSeeInvariants });
  const replay = useApi<ReplayState>('replay', '/replay');
  const notices = useApi<Notice[]>('notices', '/notifications');
  const [menuOpen, setMenuOpen] = useState(false);

  const siteRows = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];
  const firstSite = siteRows[0];
  const allowedRoutes = me.data ? visibleRoutes(me.data.role) : null;
  const allTabs: ReadonlyArray<{ key: string; route: CockpitRoute; label: string; href: string | null; active: boolean }> = [
    { key: 'overview', route: '/cockpit', label: 'Dashboard', href: '/cockpit', active: pathname === '/cockpit' },
    { key: 'sites', route: '/cockpit/sites', label: 'Sites', href: firstSite ? `/cockpit/sites/${encodeURIComponent(firstSite.id)}` : '/cockpit/settings', active: pathname.startsWith('/cockpit/sites') },
    { key: 'workforce', route: '/cockpit/workforce', label: 'Workforce', href: '/cockpit/workforce', active: pathname.startsWith('/cockpit/workforce') },
    { key: 'stock', route: '/cockpit/stock', label: 'Materials', href: '/cockpit/stock', active: pathname.startsWith('/cockpit/stock') },
    { key: 'ripple', route: '/cockpit/ripple', label: 'Ripple Sim', href: '/cockpit/ripple', active: pathname.startsWith('/cockpit/ripple') },
    { key: 'cash', route: '/cockpit/cash', label: 'Cash', href: '/cockpit/cash', active: pathname.startsWith('/cockpit/cash') },
    { key: 'voice', route: '/cockpit/voice', label: 'Voice Feed', href: '/cockpit/voice', active: pathname.startsWith('/cockpit/voice') },
  ];
  const tabs = allowedRoutes ? allTabs.filter((tab) => allowedRoutes.has(tab.route)) : [];
  const save = (change: Parameters<typeof update.mutate>[0]): void => update.mutate(change, { onError: (error) => notify('problem', errorText(error)) });
  const unread = notices.data?.filter((notice) => !notice.read).length ?? 0;
  const report = invariants.data;
  const allHold = report !== undefined && report.passed === report.total;
  const avatar = safeHref(me.data?.avatar_url);
  const roleKey = me.data ? normalizeRole(me.data.role) : null;
  const roleLabel = roleKey ? t(ROLE[roleKey]) : null;
  const initials = (me.data?.name ?? '').split(/\s+/).map((part) => part.charAt(0)).slice(0, 2).join('').toUpperCase();

  return (
    <header className="mb-6 flex flex-wrap items-center justify-between gap-x-3 gap-y-3">
      <Mark />
      {/* A row of its own on narrower screens, whatever else has loaded. */}
      <div className="order-last flex min-w-0 basis-full justify-center min-[1500px]:order-none min-[1500px]:basis-auto">
      <nav aria-label={t('Main')} className="max-w-full overflow-x-auto rounded-full bg-(--bezel) p-1 [scrollbar-width:none]">
        <ul className="flex w-max items-center">
          {tabs.map((tab) => (
            <li key={tab.key}>
              <Link href={tab.href ?? '/cockpit'} aria-current={tab.active ? 'page' : undefined} aria-disabled={tab.href === null || undefined} onClick={(event) => { if (tab.href === null) event.preventDefault(); }}
                className={`relative block whitespace-nowrap rounded-full px-4 py-2 text-sm ${tab.active ? 'text-white' : 'hover:bg-current/6'} ${tab.href === null ? 'opacity-50' : ''}`}>
                {tab.active && <m.span layoutId="cockpit-tab" aria-hidden className="absolute inset-0 rounded-full bg-(--accent)" transition={{ type: 'spring', stiffness: 420, damping: 36 }} />}
                <span className="relative">{t(tab.label)}</span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {replay.data?.active && <span role="status" className="cursor-default select-none rounded-full bg-amber px-3 py-1.5 text-[13px] font-medium text-obsidian" title={replay.data.label ?? undefined}>{t('AI: Replay (offline)')}</span>}
        {canSeeInvariants && (
          <button type="button" onClick={() => open({ kind: 'invariants' })} className="flex h-9 min-w-40 items-center justify-center gap-2 rounded-full border border-(--line) px-3 text-[13px] hover:bg-current/6">
            <span aria-hidden className={`size-2 rounded-full ${report === undefined ? 'bg-current/40' : allHold ? 'bg-emerald' : 'bg-crimson'}`} />
            {report === undefined
              ? t('Invariants: not available')
              : <span>{t('Invariants')}: <span className="num">{report.passed}/{report.total}</span> {t(allHold ? 'OK' : 'need review')}</span>}
          </button>
        )}
        <span role="status" className="sr-only">{t(live ? 'Live updates on' : 'Refreshing every 30 seconds')}</span>
        <div role="group" aria-label={t('Language')} className="flex rounded-full bg-current/7 p-0.5">
          {LANGUAGES.map(({ id, label }) => (
            <button key={id} type="button" lang={id} aria-pressed={locale === id} onClick={() => save({ locale: id })} className={`h-8 rounded-full px-2.5 text-[13px] ${locale === id ? 'bg-(--bezel) font-medium' : ''}`}>{label}</button>
          ))}
        </div>
        <button type="button" role="switch" aria-checked={preferences.theme === 'dark'} aria-label={t('Dark appearance')} onClick={() => save({ theme: preferences.theme === 'dark' ? 'light' : 'dark' })} className="flex h-9 items-center gap-2 rounded-full bg-current/7 px-3">
          <Sun size={16} className={preferences.theme === 'dark' ? 'opacity-45' : ''} /><Moon size={16} className={preferences.theme === 'dark' ? '' : 'opacity-45'} />
        </button>
        <div className="relative">
          <IconButton label={unread > 0 ? t('Notifications, {n} unread', { n: unread }) : t('Notifications')} onClick={() => open({ kind: 'notices' })} className="bg-current/7 hover:bg-current/12"><Bell size={17} /></IconButton>
          {unread > 0 && <span aria-hidden className="pointer-events-none absolute right-0.5 top-0.5 size-2.5 rounded-full bg-(--accent)" />}
        </div>
        <div className="relative">
          <button
            type="button"
            onClick={() => setMenuOpen((v) => !v)}
            aria-expanded={menuOpen}
            aria-haspopup="menu"
            aria-label={me.data?.name ? `${me.data.name}${roleLabel ? ` (${roleLabel})` : ''}` : t('Preferences')}
            title={me.data?.name ?? t('Preferences')}
            className="flex h-10 items-center gap-2 rounded-full bg-obsidian pl-1 pr-3 text-[13px] font-medium text-white transition hover:bg-obsidian-2"
          >
            <span className="grid size-8 shrink-0 place-items-center overflow-hidden rounded-full bg-white/14 text-xs font-semibold text-white">
              {avatar
                // eslint-disable-next-line @next/next/no-img-element
                ? <img src={avatar} alt="" className="size-full object-cover" />
                : initials || <UserRoundCog size={15} />}
            </span>
            {me.data?.name && (
              <span className="hidden max-w-36 truncate sm:inline">{me.data.name}</span>
            )}
            {roleLabel && (
              <span className="hidden rounded-full bg-(--accent) px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white md:inline">
                {roleLabel}
              </span>
            )}
          </button>
          {menuOpen && (
            <>
              <div className="fixed inset-0 z-30" aria-hidden onClick={() => setMenuOpen(false)} />
              <div
                role="menu"
                className="absolute right-0 top-12 z-40 w-60 rounded-2xl border border-white/12 bg-obsidian p-2 text-sm text-white shadow-2xl"
              >
                <div className="mb-1.5 border-b border-white/10 px-3 pb-2.5 pt-1.5">
                  <p className="truncate font-medium">{me.data?.name || t('Account')}</p>
                  {roleLabel && (
                    <span className="mt-1 inline-flex rounded-full bg-(--accent) px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white">
                      {roleLabel}
                    </span>
                  )}
                </div>
                <Link
                  role="menuitem"
                  href="/cockpit/settings?tab=profile"
                  onClick={() => setMenuOpen(false)}
                  className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left hover:bg-white/10"
                >
                  <UserRoundCog size={15} />
                  {t('Profile')}
                </Link>
                <button
                  role="menuitem"
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    open({ kind: 'preferences' });
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left hover:bg-white/10"
                >
                  <Settings size={15} />
                  {t('Preferences')}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </header>
  );
}

function Rail() {
  const { t } = useT();
  const pathname = usePathname();
  const { open, notify } = useCockpit();
  const errorText = useErrorText();
  const me = useMe();
  const [unsynced, setUnsynced] = useState<number | null>(null);
  const allowedRoutes = me.data ? visibleRoutes(me.data.role) : null;
  const visibleRail = allowedRoutes ? RAIL.filter((item) => allowedRoutes.has(item.href)) : [];

  const leave = async (warned: boolean): Promise<void> => {
    try {
      const result = await signOut(me.data?.id ?? '', { warned });
      if (result.signedOut) window.location.assign('/login');
      else setUnsynced(result.unsynced);
    } catch (error) {
      notify('problem', errorText(error));
    }
  };

  return (
    <aside className="mb-5 flex gap-2 overflow-x-auto [scrollbar-width:none] lg:sticky lg:top-5 lg:z-20 lg:mb-0 lg:h-[calc(100dvh-9rem)] lg:flex-col lg:overflow-visible">
      <IconButton label={t('Find and ask')} onClick={() => open({ kind: 'help', voice: false })} className="size-11! bg-obsidian text-white hover:bg-obsidian-2"><Search size={19} /></IconButton>
      <nav aria-label={t('More screens')} className="flex gap-2 lg:my-auto lg:flex-col">
        {visibleRail.map(({ href, label, Icon }) => {
          const active = pathname.startsWith(href);
          return (
            <Link key={href} href={href} aria-label={t(label)} aria-current={active ? 'page' : undefined} className={`group relative grid size-11 shrink-0 place-items-center rounded-full ${active ? 'bg-(--accent) text-white' : 'bg-current/7 hover:bg-current/12'}`}>
              <Icon size={18} />
              <span aria-hidden className="pointer-events-none absolute left-[52px] z-20 hidden whitespace-nowrap rounded-full bg-obsidian px-3 py-1 text-[13px] text-white opacity-0 shadow-lg ring-1 ring-white/15 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100 lg:block">{t(label)}</span>
            </Link>
          );
        })}
      </nav>
      {process.env.NODE_ENV !== 'production' && <IconButton label={t('WhatsApp simulator')} onClick={() => open({ kind: 'whatsapp' })} className="size-11! bg-current/7"><MessageCircle size={18} /></IconButton>}
      <IconButton label={t('Sign out')} onClick={() => void leave(false)} className="size-11! bg-current/7 hover:bg-current/12"><LogOut size={18} /></IconButton>
      {unsynced !== null && (
        <Overlay kind="modal" title={t('Entries not sent yet')} onClose={() => setUnsynced(null)}
          footer={<><Button onClick={() => void leave(true)}>{t('Sign out anyway')}</Button><Button look="primary" onClick={() => setUnsynced(null)}>{t('Stay signed in')}</Button></>}>
          <p className="text-sm leading-relaxed">{t('{n} entries exist only on this device. They will be sent when you sign in here again within seven days of recording them.', { n: unsynced })}</p>
        </Overlay>
      )}
    </aside>
  );
}

function Overlays() {
  const { overlay, close } = useCockpit();
  const role = useMe().data?.role;
  if (!overlay) return null;
  switch (overlay.kind) {
    case 'math': return <ShowMyMathDrawer key={overlay.traceId} traceId={overlay.traceId} onClose={close} />;
    case 'assumptions': return canViewSection(role, 'assumptions') ? <AssumptionsDrawer onClose={close} /> : null;
    case 'help': return <HelpBotDrawer voice={overlay.voice} onClose={close} />;
    case 'preferences': return <PreferencesModal onClose={close} />;
    case 'invariants': return canViewSection(role, 'invariants') ? <InvariantsDrawer onClose={close} /> : null;
    case 'notices': return <NoticesDrawer onClose={close} />;
    case 'whatsapp': return WhatsAppSimulatorDrawer ? <WhatsAppSimulatorDrawer onClose={close} /> : null;
  }
}

function Toasts() {
  const { toasts } = useCockpit();
  return (
    <div aria-live="assertive" className="pointer-events-none fixed inset-x-0 bottom-6 z-30 grid justify-items-center gap-2 px-24">
      {toasts.map((toast) => (
        <m.p key={toast.id} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="flex items-center gap-2.5 rounded-full bg-obsidian px-5 py-3 text-sm text-white shadow-xl ring-1 ring-white/15">
          <span aria-hidden className={`size-2 shrink-0 rounded-full ${toast.tone === 'ok' ? 'bg-emerald' : 'bg-amber'}`} />{toast.text}
        </m.p>
      ))}
    </div>
  );
}
