import type { Metadata } from "next";
import { EnrolForm } from "@/components/auth/EnrolForm";
import { getRequestMessages } from "@/lib/messages";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export async function generateMetadata(): Promise<Metadata> {
  const { messages } = await getRequestMessages();
  return {
    title: messages.enrol.title,
    description: messages.enrol.body,
    referrer: "no-referrer",
    alternates: { canonical: "/enrol" },
  };
}

export default async function EnrolPage({ searchParams }: { searchParams: SearchParams }) {
  const { code, role } = await searchParams;
  const initialMode =
    typeof role === "string" && role.toUpperCase() === "COCKPIT" ? "password" : "pin";
  return <EnrolForm initialCode={typeof code === "string" ? code : ""} initialMode={initialMode} />;
}
