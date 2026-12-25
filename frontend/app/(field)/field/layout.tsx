import type { Metadata, Viewport } from 'next';
import type { ReactNode } from 'react';
import { FieldProvider } from '@/lib/field/session';

export const metadata: Metadata = {
  title: 'Field',
  manifest: '/manifest.webmanifest',
  icons: { icon: '/icons/icon.svg', apple: '/icons/icon-192.png' },
};
export const viewport: Viewport = { themeColor: '#111214', viewportFit: 'cover' };

/** Static on purpose: the service worker caches this HTML, so it holds no user data. */
export const dynamic = 'force-static';

export default function FieldLayout({ children }: { children: ReactNode }) {
  return <FieldProvider>{children}</FieldProvider>;
}
