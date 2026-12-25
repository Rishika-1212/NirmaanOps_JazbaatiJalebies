"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { FormError, PhoneInput, SecretInput } from "@/components/auth/fields";
import { Button } from "@/components/ui/Button";
import { SlidingPillNav } from "@/components/ui/SlidingPillNav";
import {
  authApi,
  destinationFor,
  GOOGLE_SIGN_IN_URL,
  hasSessionHint,
  restoreSession,
} from "@/lib/api/client";
import { passwordLoginSchema, pinLoginSchema } from "@/lib/auth-schemas";
import { useErrorText } from "@/lib/i18n";
import { useSession } from "@/lib/use-session";

type Method = "pin" | "password";

interface LoginFormProps {
  next: string | null;
  /** Back from Google: the refresh cookie is set but this tab has no token yet. */
  returningFromSso: boolean;
}

export function LoginForm({ next, returningFromSso }: LoginFormProps) {
  const t = useTranslations("login");
  const field = useTranslations("field");
  const errorText = useErrorText();
  const router = useRouter();
  const session = useSession();
  const layoutId = useId();
  const [method, setMethod] = useState<Method>("pin");
  const [ssoFailed, setSsoFailed] = useState(false);
  const [restoring, setRestoring] = useState(returningFromSso);

  const form = useForm({
    resolver: zodResolver(method === "pin" ? pinLoginSchema : passwordLoginSchema),
    defaultValues: { phone: "", secret: "" },
  });

  // Someone still signed in should not have to type a PIN again.
  useEffect(() => {
    if (!returningFromSso && !hasSessionHint()) return;
    let current = true;
    setRestoring(true);
    restoreSession()
      .catch(() => null)
      .then((user) => {
        if (!current || user) return;
        setRestoring(false);
        setSsoFailed(returningFromSso);
      });
    return () => {
      current = false;
    };
  }, [returningFromSso]);

  // The single place that leaves this page, for both a restored and a new session.
  useEffect(() => {
    if (session.status === "authenticated") router.replace(destinationFor(session.user, next));
  }, [session, next, router]);

  const providers = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: ({ signal }) => authApi.providers(signal),
  });

  const login = useMutation({
    mutationFn: ({ phone, secret }: { phone: string; secret: string }) =>
      authApi.login(method === "pin" ? { phone, pin: secret } : { phone, password: secret }),
    onMutate: () => setSsoFailed(false),
    onError: () => {
      form.resetField("secret");
      form.setFocus("secret");
    },
  });

  if (restoring || session.status === "authenticated") {
    return (
      <p role="status" className="py-16 text-center text-lg font-medium">
        {t("restoring")}
      </p>
    );
  }

  return (
    <FormProvider {...form}>
      <h1 className="text-3xl font-bold">{t("title")}</h1>
      <p className="mt-2 leading-relaxed text-ink-soft">{t("body")}</p>

      <form
        noValidate
        method="post"
        onSubmit={form.handleSubmit((values) => login.mutate(values))}
        className="mt-7 grid gap-5"
      >
        <PhoneInput />
        <SlidingPillNav
          items={[
            { id: "pin", label: t("usePin") },
            { id: "password", label: t("usePassword") },
          ]}
          activeId={method}
          onSelect={(selected) => {
            setMethod(selected);
            form.resetField("secret");
            login.reset();
          }}
          label={t("method")}
          layoutId={layoutId}
          tone="ink"
          className="justify-self-start"
        />
        <SecretInput
          key={method}
          name="secret"
          kind={method}
          label={field(method)}
          autoComplete="current-password"
        />
        <FormError
          message={
            login.error ? errorText(login.error) : ssoFailed ? t("ssoFailed") : null
          }
        />
        <Button type="submit" size="lg" corner busy={login.isPending}>
          {t("submit")}
        </Button>
      </form>

      {providers.data?.google && (
        <>
          <p className="my-5 flex items-center gap-4 text-sm text-ink-soft before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line">
            {t("or")}
          </p>
          {/* A full navigation: the backend redirects on to Google. */}
          <a
            href={GOOGLE_SIGN_IN_URL}
            className="flex min-h-13 items-center justify-center border border-ink/35 px-6 font-semibold hover:bg-ink/5"
          >
            {t("google")}
          </a>
        </>
      )}

      <div className="mt-7 flex flex-col border-t rule-dashed pt-4 text-sm font-medium">
        <Link href="/enrol" className="flex min-h-11 items-center underline underline-offset-4">
          {t("enrol")}
        </Link>
        <Link href="/onboarding" className="flex min-h-11 items-center underline underline-offset-4">
          {t("newContractor")}
        </Link>
      </div>
    </FormProvider>
  );
}
