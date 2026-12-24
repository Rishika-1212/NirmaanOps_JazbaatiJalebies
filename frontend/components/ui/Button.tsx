import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/cn";

type Variant = "primary" | "coral" | "dashed" | "outline" | "ghost";
type Size = "sm" | "md" | "lg";

const variants: Record<Variant, string> = {
  primary: "bg-ink text-surface hover:opacity-90",
  coral: "bg-primary-coral text-on-coral hover:opacity-90",
  dashed: "border rule-dashed border-ink-soft text-ink hover:bg-ink/5",
  outline: "border border-ink/35 text-ink hover:bg-ink/5",
  ghost: "text-ink hover:bg-ink/5",
};

const sizes: Record<Size, string> = {
  sm: "min-h-10 px-4 text-sm",
  md: "min-h-11 px-5 text-sm",
  lg: "min-h-13 px-7 text-base",
};

interface BaseProps {
  variant?: Variant;
  size?: Size;
  /** Coral arrow set into the top-right corner. */
  corner?: boolean;
  icon?: ReactNode;
  busy?: boolean;
  className?: string;
  children: ReactNode;
}

type AsButton = BaseProps & Omit<ComponentProps<"button">, keyof BaseProps> & { href?: undefined };
type AsLink = BaseProps & Omit<ComponentProps<typeof Link>, keyof BaseProps | "href"> & { href: string };

export type ButtonProps = AsButton | AsLink;

function CornerArrow() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      width="14"
      height="14"
      className="absolute right-1.5 top-1.5 fill-primary-coral transition-transform duration-150 ease-page group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
    >
      <path d="M0 0h16v16l-5.5-4.2V5.5H4.2z" />
    </svg>
  );
}

export function Button(props: ButtonProps) {
  const { variant = "primary", size = "md", corner, icon, busy, className, children, ...rest } =
    props;
  const classes = cn(
    "group relative inline-flex select-none items-center justify-center gap-2.5 font-semibold",
    "transition-[opacity,background-color,transform] duration-150 ease-page active:scale-[0.98]",
    "disabled:pointer-events-none disabled:opacity-50",
    variants[variant],
    sizes[size],
    corner && "pr-10",
    className,
  );
  const content = (
    <>
      {icon}
      <span>{children}</span>
      {corner && <CornerArrow />}
    </>
  );

  if (rest.href !== undefined) {
    return (
      <Link {...rest} className={classes}>
        {content}
      </Link>
    );
  }
  const { disabled, type = "button", ...button } = rest;
  delete button.href;
  return (
    <button
      {...button}
      type={type}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={classes}
    >
      {content}
    </button>
  );
}
