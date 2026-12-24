import { cn } from "@/lib/cn";

/** Tower crane on a square grid. Strokes sit on half pixels at 32px to stay sharp. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 32 32"
      width="32"
      height="32"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.25"
      className={cn("shrink-0", className)}
    >
      <path d="M9.5 29.5v-26h5v26M9.5 8.5h5M9.5 13.5h5M9.5 18.5h5M9.5 23.5h5" />
      <path d="M9.5 13.5l5-5M9.5 18.5l5-5M9.5 23.5l5-5M9.5 28.5l5-5" />
      <path d="M2.5 8.5h27M14.5 3.5l15 5M9.5 3.5l-7 5M2.5 8.5v4h4v-4M5.5 29.5h13" />
      <path d="M24.5 8.5v7" />
      <path d="M20.5 15.5h8v8h-8z" className="fill-primary-coral" stroke="none" />
    </svg>
  );
}
