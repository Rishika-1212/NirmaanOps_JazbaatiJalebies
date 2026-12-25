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
import { ApiError, authApi, destinationFor } from "@/lib/api/client";
import { enrolPasswordSchema, enrolSchema } from "@/lib/auth-schemas";
import { useErrorText } from "@/lib/i18n";

const QrScanner = dynamic(() => import("@/components/auth/QrScanner"), { ssr: false });

export function EnrolForm({
  initialCode,
  initialMode = "pin",
}: {
  initialCode: string;
  initialMode?: "pin" | "password";
}) {
  const t = useTranslations("enrol");
  const field = useTranslations("field");
  const errorText = useErrorText();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [scanner, setScanner] = useState<"idle" | "open" | "closed">("idle");
  const [mode, setMode] = useState<"pin" | "password">(initialMode);

  const pinForm = useForm({
    resolver: zodResolver(enrolSchema),
    defaultValues: { code: initialCode, pin: "", confirmPin: "" },
  });

  const passwordForm = useForm({
    resolver: zodResolver(enrolPasswordSchema),
    defaultValues: { code: initialCode, password: "", confirmPassword: "" },
  });

  useEffect(() => {
    if (initialCode || initialMode === "password") {
      window.history.replaceState(null, "", "/enrol");
    }
  }, [initialCode, initialMode]);

  const enrol = useMutation({
    mutationFn: (payload: { code: string; secret: string }) => authApi.enrol(payload),
    onSuccess: (user) => {
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      void queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace(destinationFor(user));
    },
    onError: (err, variables) => {
      if (err instanceof ApiError) {
        const key = err.hasSpecificSpeakKey ?? "";
        if (key === "error.auth.password_short" || key === "error.auth.password_weak") {
          setMode("password");
          passwordForm.setValue("code", variables.code, { shouldValidate: false });
        } else if (key === "error.auth.pin_format" || key === "error.auth.pin_weak") {
          setMode("pin");
          pinForm.setValue("code", variables.code, { shouldValidate: false });
        }
      }
    },
  });

  const switchMode = (next: "pin" | "password") => {
    if (next === mode) return;
    const currentCode = mode === "pin" ? pinForm.getValues("code") : passwordForm.getValues("code");
    if (next === "pin") pinForm.setValue("code", currentCode, { shouldValidate: false });
    else passwordForm.setValue("code", currentCode, { shouldValidate: false });
    enrol.reset();
    setMode(next);
  };

  const activeError = enrol.error ? errorText(enrol.error) : null;

  return (
    <>
      <h1 className="text-3xl font-bold">{t("title")}</h1>
      <p className="mt-2 leading-relaxed text-ink-soft">
        {mode === "password"
          ? "Office roles (Owner, PM, Engineer, Accountant) set a password of at least 12 characters."
          : t("body")}
      </p>

      <div
        role="tablist"
        aria-label="Credential type"
        className="mt-5 grid grid-cols-2 rounded-full border border-line bg-surface p-1 text-sm"
      >
        <button
          type="button"
          role="tab"
          aria-selected={mode === "pin"}
          onClick={() => switchMode("pin")}
          className={`min-h-10 rounded-full font-medium transition ${
            mode === "pin" ? "bg-ink text-surface" : "text-ink-soft hover:text-ink"
          }`}
        >
          6-digit PIN (Field)
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "password"}
          onClick={() => switchMode("password")}
          className={`min-h-10 rounded-full font-medium transition ${
            mode === "password" ? "bg-ink text-surface" : "text-ink-soft hover:text-ink"
          }`}
        >
          Password 12+ (Office)
        </button>
      </div>

      {mode === "pin" ? (
        <FormProvider {...pinForm}>
          <form
            noValidate
            method="post"
            onSubmit={pinForm.handleSubmit((values) =>
              enrol.mutate({ code: values.code, secret: values.pin }),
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
            <SecretInput name="pin" kind="pin" label={field("newPin")} autoComplete="new-password" />
            <SecretInput
              name="confirmPin"
              kind="pin"
              label={field("confirmPin")}
              autoComplete="new-password"
            />
            <FormError message={activeError} />
            <Button type="submit" size="lg" corner busy={enrol.isPending || enrol.isSuccess}>
              {t("submit")}
            </Button>
          </form>
        </FormProvider>
      ) : (
        <FormProvider {...passwordForm}>
          <form
            noValidate
            method="post"
            onSubmit={passwordForm.handleSubmit((values) =>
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
      )}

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
            pinForm.setValue("code", code, { shouldValidate: true });
            passwordForm.setValue("code", code, { shouldValidate: true });
            setScanner("closed");
          }}
        />
      )}
    </>
  );
}
