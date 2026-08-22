import { cn } from "@/lib/utils";

interface EmptyStateProps {
  readonly title: string;
  readonly description?: string;
  readonly action?: React.ReactNode;
  readonly className?: string;
}

/**
 * Genuine "no results" surface (design architecture.txt section 46).
 *
 * Deliberately free of illustrations — it states the situation and offers the
 * next useful action.
 */
export function EmptyState({ title, description, action, className }: EmptyStateProps) {
  return (
    <div
      className={cn(
        "rounded-card border-border bg-surface flex flex-col items-center gap-3 border px-6 py-12 text-center",
        className,
      )}
    >
      <p className="text-body font-medium">{title}</p>
      {description ? (
        <p className="text-foreground-secondary max-w-md text-table">{description}</p>
      ) : null}
      {action ? <div className="mt-1">{action}</div> : null}
    </div>
  );
}
