import { forwardRef, useId, type ComponentProps, type ReactNode } from "react";
import { cn } from "@/lib/cn";

interface InputProps extends ComponentProps<"input"> {
  label: string;
  hint?: string;
  error?: string;
  
  prefix?: string;
  trailing?: ReactNode;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, prefix, trailing, className, id, ...props },
  ref,
) {
  const generated = useId();
  const inputId = id ?? generated;
  const note = error ?? hint;
  return (
    <div>
      <label htmlFor={inputId} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <div
        className={cn(
          "mt-1.5 flex min-h-12 items-center border bg-surface-raised focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink",
          error ? "border-danger-crimson" : "border-ink-soft",
        )}
      >
        {prefix && (
          <span aria-hidden="true" className="num pl-3.5 text-ink-soft">
            {prefix}
          </span>
        )}
        <input
          {...props}
          ref={ref}
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={note ? `${inputId}-note` : undefined}
          className={cn(
            "min-w-0 flex-1 bg-transparent px-3.5 py-2.5 text-base text-ink placeholder:text-ink-soft focus-visible:outline-none",
            className,
          )}
        />
        {trailing}
      </div>
      {note && (
        <p
          id={`${inputId}-note`}
          role={error ? "alert" : undefined}
          className={cn("mt-1.5 text-sm", error ? "font-medium text-ink" : "text-ink-soft")}
        >
          {note}
        </p>
      )}
    </div>
  );
});
