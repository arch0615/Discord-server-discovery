import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Skeleton placeholders for initial loads (design architecture.txt section 47).
 * Skeletons are preferred over spinners for page-level loading so the layout
 * does not jump when data arrives.
 */
export function LoadingRows({
  rows = 5,
  className,
}: {
  readonly rows?: number;
  readonly className?: string;
}) {
  return (
    <div className={cn("space-y-2", className)} aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading…</span>
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton key={index} className="h-12 w-full" />
      ))}
    </div>
  );
}

/** Skeleton shaped like a dashboard metric card. */
export function LoadingCard({ className }: { readonly className?: string }) {
  return (
    <div
      className={cn("rounded-card border-border bg-surface border p-5", className)}
      aria-busy="true"
    >
      <Skeleton className="h-3 w-24" />
      <Skeleton className="mt-3 h-8 w-20" />
      <Skeleton className="mt-3 h-3 w-16" />
    </div>
  );
}
