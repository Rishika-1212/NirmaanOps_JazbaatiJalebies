import { cn } from "@/lib/cn";

/** Give it the size of what it stands in for. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn("animate-skeleton bg-ink/10", className)} />;
}
