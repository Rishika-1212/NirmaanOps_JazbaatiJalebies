"use client";

import { useTranslations } from "next-intl";
import { useId, useState, type ComponentProps } from "react";
import { useController, useFormContext } from "react-hook-form";
import { Input } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import type { InvalidKey } from "@/lib/auth-schemas";


export function useFieldError(name: string): string | undefined {
  const t = useTranslations("invalid");
  const { formState } = useFormContext();
  const message = formState.errors[name]?.message;
  return typeof message === "string" ? t(message as InvalidKey) : undefined;
}

type FormInputProps = Omit<ComponentProps<typeof Input>, "error" | "name"> & { name: string };

export function FormInput({ name, ...props }: FormInputProps) {
  const { register } = useFormContext();
  return <Input {...props} {...register(name)} error={useFieldError(name)} />;
}

export function PhoneInput() {
  const t = useTranslations("field");
  const { register } = useFormContext();
  const error = useFieldError("phone");
  return (
    <div className="grid gap-1.5">
      <label htmlFor="login-phone-input" className="text-sm font-medium text-stone-900">
        {t("phone")}
      </label>
      <input
        id="login-phone-input"
        type="text"
        inputMode="tel"
        autoComplete="one-time-code"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        maxLength={16}
        {...register("phone")}
        className="num w-full rounded-none border border-stone-900 bg-white px-3.5 py-3 text-base text-stone-900 outline-none focus:ring-2 focus:ring-stone-900"
      />
      {error ? (
        <p role="alert" className="text-xs text-red-600">{error}</p>
      ) : (
        <p className="text-xs text-stone-500">{t("phoneHint")}</p>
      )}
    </div>
  );
}

interface SecretInputProps {
  name: string;
  label: string;
  kind: "pin" | "password";
  autoComplete: "current-password" | "new-password" | "one-time-code";
}

export function SecretInput({ name, label, kind, autoComplete }: SecretInputProps) {
  const t = useTranslations("field");
  const [visible, setVisible] = useState(false);
  return (
    <FormInput
      name={name}
      label={label}
      type={visible ? "text" : "password"}
      inputMode={kind === "pin" ? "numeric" : undefined}
      maxLength={kind === "pin" ? 6 : undefined}
      autoComplete={autoComplete}
      className={kind === "pin" ? "num tracking-[0.3em]" : undefined}
      trailing={
        <button
          type="button"
          aria-pressed={visible}
          onClick={() => setVisible((current) => !current)}
          className="min-h-11 px-3.5 text-sm font-medium text-ink"
        >
          {visible ? t("hide") : t("show")}
        </button>
      }
    />
  );
}

interface ChoiceProps<Value extends string> {
  name: string;
  legend: string;
  options: ReadonlyArray<{ value: Value; label: string; lang?: string }>;
  columns?: 2 | 3;
}

export function Choice<Value extends string>({ name, legend, options, columns = 2 }: ChoiceProps<Value>) {
  const { register } = useFormContext();
  const error = useFieldError(name);
  return (
    <fieldset>
      <legend className="text-sm font-medium text-ink">{legend}</legend>
      <div className={cn("mt-2 grid gap-2", columns === 3 ? "sm:grid-cols-3" : "sm:grid-cols-2")}>
        {options.map((option) => (
          <label
            key={option.value}
            lang={option.lang}
            className="flex min-h-12 cursor-pointer items-center gap-3 border border-ink-soft/50 px-3.5 py-2 text-sm font-medium text-ink has-checked:border-ink has-checked:bg-ink/5 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink"
          >
            <input
              type="radio"
              value={option.value}
              {...register(name)}
              className="size-4 shrink-0 accent-primary-coral focus-visible:outline-none"
            />
            {option.label}
          </label>
        ))}
      </div>
      {error && (
        <p role="alert" className="mt-1.5 text-sm font-medium text-ink">
          {error}
        </p>
      )}
    </fieldset>
  );
}


export function FormError({ message }: { message: string | null }) {
  return (
    <div role="alert">
      {message && (
        <p className="border-l-4 border-danger-crimson bg-danger-crimson/10 px-4 py-3 text-sm font-medium text-ink">
          {message}
        </p>
      )}
    </div>
  );
}
