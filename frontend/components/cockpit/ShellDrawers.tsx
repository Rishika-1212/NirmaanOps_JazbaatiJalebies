'use client';

import { CheckCircle2, CircleAlert } from 'lucide-react';
import Link from 'next/link';
import { safeHref } from '@/lib/api/client';
import { useAction, useApi } from '@/lib/api/hooks';
import type { InvariantReport, Notice } from '@/lib/api/types';
import { formatDateTime } from '@/lib/format';
import { useT } from './context';
import { AsOf, Button, Empty, Loaded, Overlay } from './ui_compat';

export function InvariantsDrawer({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const query = useApi<InvariantReport>('invariants', '/invariants');
  return (
    <Overlay kind="drawer" title={t('Invariants')} onClose={onClose}>
      <p className="mb-3 text-sm opacity-85">{t('Rules the records must satisfy at all times. A rule that does not hold needs a person to look.')}</p>
      <div className="min-h-72">
        <Loaded query={query}>
          {(report) => (
            <>
              <ul className="divide-y divide-(--line) border-y border-(--line) text-sm">
                {report.items.map((item) => (
                  <li key={item.id} className="flex gap-3 py-3">
                    {item.ok ? <CheckCircle2 size={20} className="shrink-0 text-emerald" /> : <CircleAlert size={20} className="shrink-0 text-crimson" />}
                    <div><p>{item.label} <span className="sr-only">{item.ok ? t('holds') : t('does not hold')}</span></p>{item.detail && <p className="opacity-85">{item.detail}</p>}</div>
                  </li>
                ))}
              </ul>
              <AsOf at={report.as_of} className="mt-3 block" />
            </>
          )}
        </Loaded>
      </div>
    </Overlay>
  );
}

const NOTICE_TOPICS = ['notices'];

export function NoticesDrawer({ onClose }: { onClose: () => void }) {
  const { t, locale } = useT();
  const query = useApi<Notice[]>('notices', '/notifications');
  const markRead = useAction(NOTICE_TOPICS);
  const unread = query.data?.some((notice) => !notice.read) ?? false;
  return (
    <Overlay kind="drawer" title={t('Notifications')} onClose={onClose}
      footer={<Button disabled={!unread} pending={markRead.isPending} onClick={() => markRead.mutate({ path: '/notifications/read-all' })}>{t('Mark all as read')}</Button>}>
      <div className="min-h-72">
        <Loaded query={query}>
          {(notices) => notices.length === 0 ? <Empty>{t('Nothing needs your attention.')}</Empty> : (
            <ul className="divide-y divide-(--line) text-sm">
              {notices.map((notice) => {
                const href = safeHref(notice.href);
                return (
                  <li key={notice.id} className="flex gap-3 py-3">
                    <span aria-hidden className={`mt-1.5 size-2 shrink-0 rounded-full ${notice.read ? 'bg-transparent' : 'bg-(--accent)'}`} />
                    <div>
                      {href ? <Link href={href} onClick={onClose} className="font-medium underline underline-offset-4">{notice.title}</Link> : <p className="font-medium">{notice.title}</p>}
                      {notice.body && <p>{notice.body}</p>}
                      <time className="num text-xs opacity-80">{formatDateTime(notice.created_at, locale)}</time>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </Loaded>
      </div>
    </Overlay>
  );
}
