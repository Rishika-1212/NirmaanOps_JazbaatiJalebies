import type { ReactNode } from "react";
import { LogoMark } from "@/components/ui/LogoMark";

interface EmptyStateProps {
  title: string;
  body: string;
  action?: ReactNode;
}

export function EmptyState({ title, body, action }: EmptyStateProps) {
  return (
    <div className="flex max-w-md flex-col items-start gap-4 border rule-dashed p-8">
      <LogoMark className="text-ink" />
      <div>
        <h1 className="text-2xl font-bold text-ink">{title}</h1>
        <p className="mt-2 leading-relaxed text-ink-soft">{body}</p>
      </div>
      {action}
    </div>
  );
}
