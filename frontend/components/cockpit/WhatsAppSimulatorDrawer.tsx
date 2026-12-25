'use client';

import { Send } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { useAction, useApi } from '@/lib/api/hooks';
import type { SimMessage } from '@/lib/api/types';
import { formatDateTime } from '@/lib/format';
import { useErrorText, useT } from './context';
import { Button, Empty, Loaded, Overlay, TextInput } from './ui_compat';

/** Development aid. CockpitShell never offers or loads it in production builds. */
export default function WhatsAppSimulatorDrawer({ onClose }: { onClose: () => void }) {
  const { t, locale } = useT();
  const errorText = useErrorText();
  const [text, setText] = useState('');
  const query = useApi<SimMessage[]>('whatsapp', '/dev/whatsapp/messages', { pollMs: 5_000 });
  const send = useAction(['whatsapp']);
  const submit = (event: FormEvent): void => {
    event.preventDefault();
    const body = text.trim();
    if (body) send.mutate({ path: '/dev/whatsapp/messages', body: { text: body } }, { onSuccess: () => setText('') });
  };
  return (
    <Overlay kind="drawer" title={t('WhatsApp simulator')} onClose={onClose}>
      <div className="flex h-full flex-col gap-3">
        <div className="min-h-0 flex-1 overflow-y-auto rounded-2xl bg-current/5 p-3">
          <Loaded query={query}>
            {(messages) => messages.length === 0 ? <Empty>{t('No messages yet.')}</Empty> : (
              <ol className="space-y-2">
                {messages.map((message) => (
                  <li key={message.id} className={`w-fit max-w-[85%] rounded-2xl px-3 py-2 text-sm ${message.direction === 'IN' ? 'ml-auto bg-emerald/25' : 'bg-(--bezel)'}`}>
                    <p className="whitespace-pre-line">{message.text}</p>
                    <time className="num text-xs opacity-80">{formatDateTime(message.at, locale)}</time>
                  </li>
                ))}
              </ol>
            )}
          </Loaded>
        </div>
        {send.isError && <p role="alert" className="text-sm">{errorText(send.error)}</p>}
        <form onSubmit={submit} className="flex gap-2">
          <TextInput value={text} onChange={(event) => setText(event.target.value)} aria-label={t('Message')} placeholder={t('Message')} />
          <Button type="submit" look="primary" pending={send.isPending} disabled={!text.trim()} aria-label={t('Send')}><Send size={16} /></Button>
        </form>
      </div>
    </Overlay>
  );
}
