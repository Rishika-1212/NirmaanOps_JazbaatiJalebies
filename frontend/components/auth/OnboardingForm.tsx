"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import * as m from "framer-motion/m";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { FormProvider, useForm, type FieldValues, type Resolver } from "react-hook-form";
import type { z } from "zod";
import { Choice, FormError, FormInput, PhoneInput, SecretInput } from "@/components/auth/fields";
import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  destinationFor,
  hasSessionHint,
  homeForRole,
  onboardingApi,
  restoreSession,
} from "@/lib/api/client";
import {
  accountSchema,
  companySchema,
  INDUSTRIES,
  PAYROLL_CYCLES,
  setupSchema,
  VOICE_LANGS,
} from "@/lib/auth-schemas";
import { LOCALE_NAMES, useErrorText, useLocaleSwitch } from "@/lib/i18n";
import { pageVariants } from "@/lib/motion";

type Account = z.output<typeof accountSchema>;
type Company = z.output<typeof companySchema>;
type Setup = z.output<typeof setupSchema>;

type StepId = "account" | "company" | "setup";

interface Answers {
  account?: Account;
  company?: Company;
  setup?: Setup;
}

export function OnboardingForm({ wantsImport }: { wantsImport: boolean }) {
  const router = useRouter();
  const [access, setAccess] = useState<"checking" | "guest" | "member">("checking");

  useEffect(() => {
    let current = true;
    const check = async () => {
      const user = hasSessionHint() ? await restoreSession().catch(() => null) : null;
      if (!current) return;
      const destination = user ? destinationFor(user) : null;
      if (destination && destination !== "/onboarding") router.replace(destination);
      else setAccess(user ? "member" : "guest");
    };
    void check();
    return () => {
      current = false;
    };
  }, [router]);

  if (access === "checking") {
    return (
      <div aria-busy="true" className="grid gap-5">
        <Skeleton className="h-9 w-3/4" />
        <Skeleton className="h-12" />
        <Skeleton className="h-12" />
        <Skeleton className="h-12" />
        <Skeleton className="h-13" />
      </div>
    );
  }
  return <Steps needsAccount={access === "guest"} wantsImport={wantsImport} />;
}

function Steps({ needsAccount, wantsImport }: { needsAccount: boolean; wantsImport: boolean }) {
  const t = useTranslations("onboarding");
  const common = useTranslations("common");
  const field = useTranslations("field");
  const errorText = useErrorText();
  const router = useRouter();
  const { locale } = useLocaleSwitch();
  const steps: readonly StepId[] = needsAccount
    ? ["account", "company", "setup"]
    : ["company", "setup"];
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<Answers>({});
  // Retrying the same answers reuses the key, so a weak signal cannot create two
  // companies. Changed answers are a new request and get a new one.
  const attempt = useRef<{ answers: string; key: string } | null>(null);
  const step = steps[index] ?? "company";

  const submit = useMutation({
    mutationFn: ({ account, company, setup }: Answers & { company: Company; setup: Setup }) => {
      const serialised = JSON.stringify({ account, company, setup });
      if (attempt.current?.answers !== serialised) {
        attempt.current = { answers: serialised, key: createKey() };
      }
      return onboardingApi.complete(
        {
          org_name: company.orgName,
          industry_template: company.industry,
          payroll_cycle: company.payroll,
          voice_lang: setup.voiceLang,
          owner: account && { name: account.name, phone: account.phone, password: account.password },
        },
        attempt.current.key,
      );
    },
    onSuccess: (user, { setup }) => {
      if (!user) router.replace("/login");
      else if (setup.importer === "now") router.replace("/cockpit?setup=import");
      else router.replace(homeForRole(user.role));
    },
  });

  const advance = (patch: Answers) => {
    const next = { ...answers, ...patch };
    setAnswers(next);
    if (index < steps.length - 1) setIndex(index + 1);
    else if (next.company && next.setup)
      submit.mutate({ ...next, company: next.company, setup: next.setup });
  };

  const footer = (label: string) => (
    <>
      <FormError message={submit.error ? errorText(submit.error) : null} />
      <div className="flex gap-3">
        {index > 0 && (
          <Button
            variant="outline"
            size="lg"
            disabled={submit.isPending}
            onClick={() => {
              submit.reset();
              setIndex(index - 1);
            }}
          >
            {common("back")}
          </Button>
        )}
        <Button
          type="submit"
          size="lg"
          corner
          className="flex-1"
          busy={submit.isPending || submit.isSuccess}
        >
          {label}
        </Button>
      </div>
    </>
  );

  return (
    <>
      <h1 className="text-3xl font-bold">{t("title")}</h1>
      <p className="mt-2 text-sm text-ink-soft">
        {t("progress", { step: index + 1, total: steps.length })}
      </p>
      <div aria-hidden="true" className="mt-3 flex gap-1.5">
        {steps.map((id, position) => (
          <span
            key={id}
            className={position <= index ? "h-1 flex-1 bg-primary-coral" : "h-1 flex-1 bg-line"}
          />
        ))}
      </div>

      <m.div key={step} variants={pageVariants} initial="initial" animate="enter" className="mt-7">
        {step === "account" && (
          <StepForm
            schema={accountSchema}
            defaults={{ name: "", phone: "", password: "", confirmPassword: "", ...answers.account }}
            onNext={(account) => advance({ account })}
            title={t("account.title")}
            body={t("account.body")}
          >
            <FormInput name="name" label={field("name")} autoComplete="name" />
            <PhoneInput />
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
            {footer(common("next"))}
          </StepForm>
        )}
        {step === "company" && (
          <StepForm
            schema={companySchema}
            defaults={{ orgName: "", ...answers.company }}
            onNext={(company) => advance({ company })}
            title={t("org.title")}
          >
            <FormInput name="orgName" label={t("org.name")} autoComplete="organization" />
            <Choice
              name="industry"
              legend={t("org.industry")}
              options={INDUSTRIES.map((value) => ({ value, label: t(`industry.${value}`) }))}
            />
            <Choice
              name="payroll"
              legend={t("org.payroll")}
              columns={3}
              options={PAYROLL_CYCLES.map((value) => ({ value, label: t(`payroll.${value}`) }))}
            />
            {footer(common("next"))}
          </StepForm>
        )}
        {step === "setup" && (
          <StepForm
            schema={setupSchema}
            defaults={{
              voiceLang: locale === "hi-Latn" ? "hi" : locale,
              importer: wantsImport ? "now" : "skip",
              ...answers.setup,
            }}
            onNext={(setup) => advance({ setup })}
            title={t("setup.title")}
          >
            <Choice
              name="voiceLang"
              legend={t("setup.voice")}
              columns={3}
              options={VOICE_LANGS.map((value) => ({
                value,
                label: value === "en" ? t("setup.english") : LOCALE_NAMES[value],
                lang: value,
              }))}
            />
            <Choice
              name="importer"
              legend={t("setup.importer")}
              options={[
                { value: "now", label: t("setup.importNow") },
                { value: "skip", label: t("setup.importSkip") },
              ]}
            />
            {footer(t("submit"))}
          </StepForm>
        )}
      </m.div>

      {needsAccount && (
        <Link
          href="/login"
          className="mt-6 flex min-h-11 items-center text-sm font-medium underline underline-offset-4"
        >
          {t("haveAccount")}
        </Link>
      )}
    </>
  );
}

/** randomUUID needs https; plain http on a site network does not have it. */
function createKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

interface StepFormProps<Schema extends z.ZodType<FieldValues, FieldValues>> {
  schema: Schema;
  defaults: Partial<z.input<Schema>>;
  onNext: (values: z.output<Schema>) => void;
  title: string;
  body?: string;
  children: ReactNode;
}

function StepForm<Schema extends z.ZodType<FieldValues, FieldValues>>({
  schema,
  defaults,
  onNext,
  title,
  body,
  children,
}: StepFormProps<Schema>) {
  // The resolver's generics cannot follow a schema passed as a type parameter.
  const form = useForm<FieldValues, unknown, FieldValues>({
    resolver: zodResolver(schema) as unknown as Resolver<FieldValues, unknown, FieldValues>,
    defaultValues: defaults as FieldValues,
  });
  return (
    <FormProvider {...form}>
      <form
        noValidate
        method="post"
        onSubmit={form.handleSubmit((values) => onNext(values as z.output<Schema>))}
        className="grid gap-5"
      >
        <div>
          <h2 className="text-xl font-bold">{title}</h2>
          {body && <p className="mt-1 text-ink-soft">{body}</p>}
        </div>
        {children}
      </form>
    </FormProvider>
  );
}
