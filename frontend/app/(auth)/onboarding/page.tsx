import type { Metadata } from "next";
import { OnboardingForm } from "@/components/auth/OnboardingForm";
import { getRequestMessages } from "@/lib/messages";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export async function generateMetadata(): Promise<Metadata> {
  const { messages } = await getRequestMessages();
  return {
    title: messages.onboarding.title,
    description: messages.meta.description,
    alternates: { canonical: "/onboarding" },
  };
}

export default async function OnboardingPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  return <OnboardingForm wantsImport={params.import === "1"} />;
}
