import type { Metadata } from "next";
import { LoginForm } from "@/components/auth/LoginForm";
import { getRequestMessages } from "@/lib/messages";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export async function generateMetadata(): Promise<Metadata> {
  const { messages } = await getRequestMessages();
  return {
    title: messages.login.title,
    description: messages.login.body,
    alternates: { canonical: "/login" },
  };
}

export default async function LoginPage({ searchParams }: { searchParams: SearchParams }) {
  const { next, sso } = await searchParams;
  return (
    <LoginForm next={typeof next === "string" ? next : null} returningFromSso={sso === "1"} />
  );
}
