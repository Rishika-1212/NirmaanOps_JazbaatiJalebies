import { Skeleton } from "@/components/ui/Skeleton";

/** Same grid and card heights as the app screens, so content lands in place. */
export default function Loading() {
  return (
    <div aria-busy="true" className="mx-auto max-w-[1360px] px-5 py-6 sm:px-8">
      <div className="flex h-10 items-center justify-between">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-9 w-28" />
      </div>
      <Skeleton className="mt-10 h-10 w-72 max-w-full" />
      <div className="mt-8 grid gap-3 md:grid-cols-3">
        <Skeleton className="h-44" />
        <Skeleton className="h-44" />
        <Skeleton className="h-44" />
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-[1.3fr_1fr]">
        <Skeleton className="h-72" />
        <Skeleton className="h-72" />
      </div>
    </div>
  );
}
