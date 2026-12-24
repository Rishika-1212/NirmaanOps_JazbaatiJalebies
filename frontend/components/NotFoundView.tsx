"use client";

import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";

export function NotFoundView() {
  const t = useTranslations("notFound");
  return (
    <main className="grid min-h-svh place-items-center px-5">
      <EmptyState
        title={t("title")}
        body={t("body")}
        action={<Button href="/">{t("home")}</Button>}
      />
    </main>
  );
}
