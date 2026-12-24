import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { CockpitShell } from '@/components/cockpit/CockpitShell';

export const metadata: Metadata = { title: 'Cockpit' };

export default function CockpitLayout({ children }: { children: ReactNode }) {
  return <CockpitShell>{children}</CockpitShell>;
}
