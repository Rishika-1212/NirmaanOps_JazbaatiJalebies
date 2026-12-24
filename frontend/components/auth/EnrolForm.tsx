"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { ScanLine } from "lucide-react";
import { useTranslations } from "next-intl";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { FormError, FormInput, SecretInput } from "@/components/auth/fields";
import { Button } from "@/components/ui/Button";
import { authApi, destinationFor } from "@/lib/api/client";
import { enrolSchema } from "@/lib/auth-schemas";
import { useErrorText } from "@/lib/i18n";

const QrScanner = dynamic(() => import("@/components/auth/QrScanner"), { ssr: false });

export function EnrolForm({ initialCode }: { initialCode: string }) {
  const t = useTranslations("enrol");
  const field = useTranslations("field");
  const errorText = useErrorText();
  const router = useRouter();
  const [scanner, setScanner] = useState<"idle" | "open" | "closed">("idle");

  const form = useForm({
    resolver: zodResolver(enrolSchema),
    defaultValues: { code: initialCode, pin: "", confirmPin: "" },
  });

  // A code opened from a QR link should not linger in history on a shared phone.
  useEffect(() => {
    if (initialCode) window.history.replaceState(null, "", "/enrol");
  }, [initialCode]);

  const enrol = useMutation({
    mutationFn: ({ code, pin }: { code: string; pin: string }) => authApi.enrol({ code, pin }),
    onSuccess: (user) => router.replace(destinationFor(user)),
  });

  return (
    <FormProvider {...form}>
      <h1 className="text-3xl font-bold">{t("title")}</h1>
      <p className="mt-2 leading-relaxed text-ink-soft">{t("body")}</p>

      <form
        noValidate
        method="post"
        onSubmit={form.handleSubmit((values) => enrol.mutate(values))}
        className="mt-7 grid gap-5"
      >
        <Button
          variant="dashed"
          size="lg"
          icon={<ScanLine aria-hidden="true" size={20} />}
          onClick={() => setScanner("open")}
        >
          {t("scan")}
        </Button>
        <FormInput
          name="code"
          label={t("code")}
          autoComplete="one-time-code"
          autoCapitalize="characters"
          spellCheck={false}
          className="num uppercase"
        />
        <SecretInput name="pin" kind="pin" label={field("newPin")} autoComplete="new-password" />
        <SecretInput
          name="confirmPin"
          kind="pin"
          label={field("confirmPin")}
          autoComplete="new-password"
        />
        <FormError message={enrol.error ? errorText(enrol.error) : null} />
        <Button type="submit" size="lg" corner busy={enrol.isPending || enrol.isSuccess}>
          {t("submit")}
        </Button>
      </form>

      <Link
        href="/login"
        className="mt-6 flex min-h-11 items-center text-sm font-medium underline underline-offset-4"
      >
        {t("haveAccount")}
      </Link>

      {scanner !== "idle" && (
        <QrScanner
          open={scanner === "open"}
          onClose={() => setScanner("closed")}
          onCode={(code) => {
            form.setValue("code", code, { shouldValidate: true });
            setScanner("closed");
          }}
        />
      )}
    </FormProvider>
  );
}
