'use client';

import { useState, type ReactNode } from 'react';
import { useErrorText, useT } from './context';
import { Button, Labelled, Overlay, TextArea, Warning } from './ui_compat';

const MIN_REASON = 3;

/** Asks for the reason that is stored beside a decision. */
export function ReasonDialog({ title, confirmLabel, pending, error, onConfirm, onClose, children }: { title: string; confirmLabel: string; pending: boolean; error: Error | null; onConfirm: (reason: string) => void; onClose: () => void; children?: ReactNode }) {
  const { t } = useT();
  const errorText = useErrorText();
  const [reason, setReason] = useState('');
  const ready = reason.trim().length >= MIN_REASON;
  return (
    <Overlay kind="modal" title={title} onClose={onClose}
      footer={<><Button onClick={onClose}>{t('Cancel')}</Button><Button look="primary" disabled={!ready} pending={pending} onClick={() => onConfirm(reason.trim())}>{confirmLabel}</Button></>}>
      <div className="space-y-4 text-sm">
        {children}
        <Labelled label={t('Reason')} hint={t('Kept in the audit trail.')}>
          <TextArea autoFocus value={reason} maxLength={500} onChange={(event) => setReason(event.target.value)} />
        </Labelled>
        {error && <Warning>{errorText(error)}</Warning>}
      </div>
    </Overlay>
  );
}
