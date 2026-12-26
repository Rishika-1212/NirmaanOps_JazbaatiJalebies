"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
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
  const queryClient = useQueryClient();
  const [scanner, setScanner] = useState<"idle" | "open" | "closed">("idle");

  const form = useForm({
    resolver: zodResolver(enrolSchema),
    defaultValues: { code: initialCode, password: "", confirmPassword: "" },
  });

  useEffect(() => {
    if (initialCode) {
      window.history.replaceState(null, "", "/enrol");
    }
  }, [initialCode]);

  const enrol = useMutation({
    mutationFn: (payload: { code: string; secret: string }) => authApi.enrol(payload),
    onSuccess: (user) => {
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      void queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace(destinationFor(user));
    },
  });

  const activeError = enrol.error ? errorText(enrol.error) : null;

  return (
    <>
      <h1 className="text-3xl font-bold">{t("title")}</h1>
      <p className="mt-2 leading-relaxed text-ink-soft">
        Enter your enrolment code and choose a passcode of at least 12 characters.
      </p>

      <FormProvider {...form}>
        <form
          noValidate
          autoComplete="off"
          method="post"
          onSubmit={form.handleSubmit((values) =>
            enrol.mutate({ code: values.code, secret: values.password }),
          )}
          className="mt-6 grid gap-5"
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
            autoCapitalize="none"
            spellCheck={false}
            className="num"
          />
          <SecretInput
            name="password"
            kind="password"
            label={field("newPassword")}
            autoComplete="new-password"
          />
          <SecretInput
            name="confirmPassword"
            kind="password"
            label={field("confirmPassword")}
            autoComplete="new-password"
          />
          <FormError message={activeError} />
          <Button type="submit" size="lg" corner busy={enrol.isPending || enrol.isSuccess}>
            {t("submit")}
          </Button>
        </form>
      </FormProvider>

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
    </>
  );
}
