interface PageHeaderProps {
  /** Page title, rendered as the h1 for the route. */
  readonly title: string;
  /** Optional supporting line shown beneath the title. */
  readonly description?: string;
  /** Optional primary actions rendered on the trailing edge. */
  readonly actions?: React.ReactNode;
}

/**
 * Standard page heading used by every route inside the application shell.
 */
export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <header className="mb-6 flex items-start justify-between gap-4">
      <div>
        <h1 className="text-page font-semibold">{title}</h1>
        {description ? (
          <p className="text-foreground-secondary mt-1 text-body">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex shrink-0 gap-2">{actions}</div> : null}
    </header>
  );
}
