'use client';

import { AssumptionsPanel } from './AssumptionsPanel';
import { useT } from './context';
import { Overlay } from './ui_compat';

export default function AssumptionsDrawer({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  return <Overlay kind="drawer" title={t('Assumptions')} onClose={onClose}><AssumptionsPanel /></Overlay>;
}
