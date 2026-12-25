"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { LazyMotion, MotionConfig } from "framer-motion";
import type { Messages } from "next-intl";
import { ThemeProvider } from "next-themes";
import { useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api/client";
import { I18nProvider, type Locale } from "@/lib/i18n";

const loadMotion = () => import("@/lib/motion-features").then((module) => module.default);

function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 300_000,
        retry: (failures, error) =>
          failures < 2 && (!(error instanceof ApiError) || error.retryable),
      },
      // A repeated write could double-log stock; the person decides to retry.
      mutations: { retry: false },
    },
  });
}

interface ProvidersProps {
  locale: Locale;
  messages: Messages;
  children: ReactNode;
}

export function Providers({ locale, messages, children }: ProvidersProps) {
  const [queryClient] = useState(createQueryClient);
  return (
    <ThemeProvider attribute="class" defaultTheme="light" enableSystem disableTransitionOnChange>
      <I18nProvider initialLocale={locale} initialMessages={messages}>
        <QueryClientProvider client={queryClient}>
          <LazyMotion features={loadMotion} strict>
            <MotionConfig reducedMotion="user">{children}</MotionConfig>
          </LazyMotion>
        </QueryClientProvider>
      </I18nProvider>
    </ThemeProvider>
  );
}
