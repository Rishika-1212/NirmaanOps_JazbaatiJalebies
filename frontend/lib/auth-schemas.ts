import { z } from "zod";

/** Validation messages are keys under `invalid` in messages/*.json. */
export type InvalidKey =
  | "phone"
  | "pin"
  | "weakPin"
  | "pinMatch"
  | "password"
  | "weakPassword"
  | "passwordMatch"
  | "code"
  | "name"
  | "choose";

const invalid = (key: InvalidKey) => key;

/** Accepts how people write Indian numbers and returns E.164, or null. */
export function toE164(input: string): string | null {
  const compact = input.replace(/[\s().-]/g, "").replace(/^00/, "+");
  if (/^[6-9]\d{9}$/.test(compact)) return `+91${compact}`;
  if (/^0[6-9]\d{9}$/.test(compact)) return `+91${compact.slice(1)}`;
  if (/^91[6-9]\d{9}$/.test(compact)) return `+${compact}`;
  if (compact.startsWith("+91")) return /^\+91[6-9]\d{9}$/.test(compact) ? compact : null;
  return /^\+[1-9]\d{7,14}$/.test(compact) ? compact : null;
}

const phone = z.string().transform((value, context) => {
  const normalised = toE164(value);
  if (normalised === null) {
    context.addIssue({ code: "custom", message: invalid("phone") });
    return z.NEVER;
  }
  return normalised;
});

const pin = z.string().regex(/^\d{6}$/, invalid("pin"));

function isEasyPin(value: string): boolean {
  const steps = [...value].slice(1).map((digit, index) => Number(digit) - Number(value[index]));
  return steps.every((step) => step === steps[0] && Math.abs(step) <= 1);
}

const newPin = pin.refine((value) => !isEasyPin(value), invalid("weakPin"));

export const pinLoginSchema = z.object({ phone, secret: pin });
export const passwordLoginSchema = z.object({
  phone,
  secret: z.string().min(12, invalid("password")),
});

const SITE_CODE = /^[A-Z0-9][A-Z0-9-]{4,14}[A-Z0-9]$/;
const NME1_TOKEN = /^nme1\.[0-9a-fA-F-]{36}\.[0-9a-fA-F-]{36}\.[A-Za-z0-9_-]{16,128}$/;

/** Reads a typed code, a full `nme1.*` enrolment token, or the `code` parameter of a link. */
export function readSiteCode(raw: string): string | null {
  let candidate = raw.trim();
  try {
    const parsed = new URL(candidate);
    candidate = parsed.searchParams.get("code") ?? candidate;
  } catch {
    if (candidate.startsWith("/enrol?") || candidate.includes("code=")) {
      const qs = candidate.includes("?") ? candidate.slice(candidate.indexOf("?") + 1) : candidate;
      candidate = new URLSearchParams(qs).get("code") ?? candidate;
    }
  }
  const exact = candidate.replace(/\s+/g, "");
  // Preserve exact case for HMAC-signed `nme1.*` enrolment payloads.
  if (exact.toLowerCase().startsWith("nme1.")) {
    const normalised = `nme1.${exact.slice(5)}`;
    return NME1_TOKEN.test(normalised) ? normalised : null;
  }
  const upper = exact.toUpperCase();
  return SITE_CODE.test(upper) ? upper : null;
}

const samePin = {
  check: (value: { pin: string; confirmPin: string }) => value.pin === value.confirmPin,
  options: { message: invalid("pinMatch"), path: ["confirmPin"] },
};

export const enrolSchema = z
  .object({
    code: z.string().transform((value, context) => {
      const code = readSiteCode(value);
      if (code === null) {
        context.addIssue({ code: "custom", message: invalid("code") });
        return z.NEVER;
      }
      return code;
    }),
    pin: newPin,
    confirmPin: z.string(),
  })
  .refine(samePin.check, samePin.options);

export const enrolPasswordSchema = z
  .object({
    code: z.string().transform((value, context) => {
      const code = readSiteCode(value);
      if (code === null) {
        context.addIssue({ code: "custom", message: invalid("code") });
        return z.NEVER;
      }
      return code;
    }),
    password: z
      .string()
      .min(12, invalid("password"))
      .max(128, invalid("password"))
      .refine((value) => new Set(value).size >= 5, invalid("weakPassword")),
    confirmPassword: z.string(),
  })
  .refine((value) => value.password === value.confirmPassword, {
    message: invalid("passwordMatch"),
    path: ["confirmPassword"],
  });

export const INDUSTRIES = ["RESIDENTIAL", "COMMERCIAL", "INFRASTRUCTURE", "INTERIORS"] as const;
export const PAYROLL_CYCLES = ["WEEKLY", "FORTNIGHTLY", "MONTHLY"] as const;
export const VOICE_LANGS = ["mr", "hi", "en"] as const;

export const accountSchema = z
  .object({
    name: z.string().trim().min(2, invalid("name")).max(80, invalid("name")),
    phone,
    password: z
      .string()
      .min(12, invalid("password"))
      .max(128, invalid("password"))
      .refine((value) => new Set(value).size >= 5, invalid("weakPassword")),
    confirmPassword: z.string(),
  })
  .refine((value) => value.password === value.confirmPassword, {
    message: invalid("passwordMatch"),
    path: ["confirmPassword"],
  })
  .refine((value) => !value.password.includes(value.phone.replace(/^\+/, "")), {
    message: invalid("weakPassword"),
    path: ["password"],
  });

export const companySchema = z.object({
  orgName: z.string().trim().min(2, invalid("name")).max(120, invalid("name")),
  industry: z.enum(INDUSTRIES, invalid("choose")),
  payroll: z.enum(PAYROLL_CYCLES, invalid("choose")),
});

export const setupSchema = z.object({
  voiceLang: z.enum(VOICE_LANGS, invalid("choose")),
  importer: z.enum(["now", "skip"], invalid("choose")),
});
