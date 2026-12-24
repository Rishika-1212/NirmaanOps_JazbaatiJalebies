'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';
import { GuidedCamera } from '@/components/capture/GuidedCamera';
import { FieldFrame } from '@/components/voice/FieldFrame';
import { fieldText, type FieldKey } from '@/lib/field/strings';
import { useFieldSession } from '@/lib/field/session';
import { createDraft, OfflineStoreError, queueDraft } from '@/lib/offline/db';

export default function CapturePage() {
  return <FieldFrame back="/field"><Capture /></FieldFrame>;
}

function Capture() {
  const { context, locale, preferences } = useFieldSession();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FieldKey | null>(null);

  const save = async (photo: { blob: Blob; capturedAt: number }): Promise<void> => {
    if (!context) return;
    setBusy(true);
    setMessage(null);
    try {
      const draft = await createDraft({
        kind: 'RAW', owner_id: context.user_id, locale, site_id: context.site?.id ?? null,
        attachments: [{ role: 'photo', blob: photo.blob, captured_at: photo.capturedAt }],
      });
      await queueDraft(draft.id);
      router.push(`/field?draft=${encodeURIComponent(draft.id)}`);
    } catch (error) {
      setMessage(error instanceof OfflineStoreError && error.code === 'quota_exceeded' ? 'storageFull' : 'notSaved');
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-1 flex-col pt-4">
      <h1 className="sr-only">{fieldText('photo', locale)}</h1>
      <GuidedCamera locale={locale} voiceSpeed={preferences.voice_speed} speakHints={preferences.auto_speak} busy={busy} onPhoto={(photo) => void save(photo)} />
      <p role="alert" className="min-h-8 pt-2 text-center text-lg text-amber">{message && fieldText(message, locale)}</p>
    </div>
  );
}
