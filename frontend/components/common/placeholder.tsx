import { cn } from "@/lib/utils";

interface PlaceholderProps {
  /** Explains which phase delivers the real content for this area. */
  readonly children: React.ReactNode;
  readonly className?: string;
}

/**
 * Marks an area whose real implementation arrives in a later phase. Uses a
 * dashed border so it is visually distinct from a genuine empty state.
 */
export function Placeholder({ children, className }: PlaceholderProps) {
  return (
    <div
      className={cn(
        "rounded-card border border-dashed border-border-strong",
        "p-8 text-table text-foreground-muted",
        className,
      )}
    >
      {children}
    </div>
  );
}
