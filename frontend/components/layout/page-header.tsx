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
    <header className="page-header">
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 16,
        }}
      >
        <div>
          <h1 className="page-header__title">{title}</h1>
          {description ? (
            <p className="page-header__description">{description}</p>
          ) : null}
        </div>
        {actions ? <div>{actions}</div> : null}
      </div>
    </header>
  );
}
