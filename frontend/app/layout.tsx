import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Noto_Sans_Devanagari, Plus_Jakarta_Sans } from "next/font/google";
import type { ReactNode } from "react";
import { Providers } from "@/components/providers";
import { getRequestMessages } from "@/lib/messages";
import "./globals.css";

// Only the two faces in the first viewport are preloaded. The others are
// fetched when a glyph needs them, which spares English readers ~100 KB.
const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-jakarta",
});
const inter = Inter({ subsets: ["latin"], display: "swap", variable: "--font-inter" });
const devanagari = Noto_Sans_Devanagari({
  subsets: ["devanagari"],
  display: "swap",
  variable: "--font-devanagari",
  preload: false,
});
const jetbrains = JetBrains_Mono({
  subsets: ["latin", "latin-ext"],
  display: "swap",
  variable: "--font-jetbrains",
  preload: false,
});

const OG_LOCALE: Record<string, string> = {
  en: "en_IN",
  hi: "hi_IN",
  mr: "mr_IN",
  "hi-Latn": "hi_IN",
};

export async function generateMetadata(): Promise<Metadata> {
  const { locale, messages } = await getRequestMessages();
  const siteUrl = new URL(process.env.NEXT_PUBLIC_SITE_URL || "http://localhost");
  return {
    title: { default: messages.meta.title, template: `%s · ${messages.common.brand}` },
    description: messages.meta.description,
    metadataBase: siteUrl,
    alternates: { canonical: "/" },
    openGraph: {
      type: "website",
      url: "/",
      siteName: messages.common.brand,
      title: messages.meta.title,
      description: messages.meta.description,
      locale: OG_LOCALE[locale] ?? "en_IN",
    },
    twitter: {
      card: "summary_large_image",
      title: messages.meta.title,
      description: messages.meta.description,
    },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#F0F1F3",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const { locale, messages } = await getRequestMessages();
  return (
    <html
      lang={locale}
      data-scroll-behavior="smooth"
      suppressHydrationWarning
      className={`${jakarta.variable} ${inter.variable} ${devanagari.variable} ${jetbrains.variable}`}
    >
      <body>
        <Providers locale={locale} messages={messages}>
          {children}
        </Providers>
      </body>
    </html>
  );
}
