"use client";

import { useId } from "react";
import { cn } from "@/lib/cn";

interface ToggleProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  hint?: string;
}

export function Toggle({ checked, onChange, label, hint }: ToggleProps) {
  const id = useId();
  return (
    <div className="flex min-h-11 items-center justify-between gap-4">
      <div>
        <label htmlFor={id} className="text-sm font-medium text-ink">
          {label}
        </label>
        {hint && (
          <p id={`${id}-hint`} className="text-sm text-ink-soft">
            {hint}
          </p>
        )}
      </div>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative h-7 w-12 shrink-0 rounded-full border transition-colors duration-150",
          checked ? "border-primary-coral bg-primary-coral" : "border-ink-soft bg-transparent",
        )}
      >
        <span
          aria-hidden="true"
          className={cn(
            "absolute left-1 top-1/2 size-5 -translate-y-1/2 rounded-full transition-transform duration-150 ease-page",
            checked ? "translate-x-[18px] bg-on-coral" : "bg-ink-soft",
          )}
        />
      </button>
    </div>
  );
}
