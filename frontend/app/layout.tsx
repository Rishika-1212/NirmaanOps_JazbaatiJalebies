import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Noto_Sans_Devanagari, Plus_Jakarta_Sans } from "next/font/google";
import type { ReactNode } from "react";
import { Providers } from "@/components/providers";
import { getRequestMessages } from "@/lib/messages";
import "./globals.css";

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
  const base = process.env.NEXT_PUBLIC_SITE_URL || "https://nirmaanops.in";
  const siteUrl = new URL(base);
  return {
    metadataBase: siteUrl,
    title: {
      default: messages.meta.title,
      template: `%s | ${messages.common.brand}`,
    },
    description: messages.meta.description,
    keywords: [
      "NirmaanOps",
      "construction operations software",
      "Indian construction management",
      "voice-first site logging",
      "cement stock tracking",
      "labour attendance app",
      "contractor payroll India",
      "Tally XML export",
      "material-gated dispatch",
      "Marathi Hindi construction app",
    ],
    authors: [{ name: "NirmaanOps" }],
    alternates: { canonical: "/" },
    robots: {
      index: true,
      follow: true,
      googleBot: {
        index: true,
        follow: true,
      },
    },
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
            <head>
        <title>NirmaanOps ? Connected Construction Site Operations</title>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <meta
          name="description"
          content="NirmaanOps connects construction contractors, site engineers, and crews with voice-first reporting, live workforce scheduling, and cashflow control."
        />
        <meta property="og:title" content="NirmaanOps ? Connected Construction Site Operations" />
        <meta
          property="og:description"
          content="Voice-first construction operations platform for attendance, materials, risk cases, and site cashflow."
        />
        <meta property="og:type" content="website" />
        <link rel="canonical" href="https://nirmaanops.app/" />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "SoftwareApplication",
              name: "NirmaanOps",
              applicationCategory: "BusinessApplication",
              operatingSystem: "Web",
            }),
          }}
        />
      </head>
      <body>
        <Providers locale={locale} messages={messages}>
          {children}
        </Providers>
      </body>
    </html>
  );
}
