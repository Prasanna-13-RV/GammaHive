export function PageHeader({ eyebrow, title, accent, children, actions }: {
  eyebrow: string; title: string; accent?: string; children?: React.ReactNode; actions?: React.ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}{accent && <> <em className="serif-accent">{accent}</em></>}</h1>
        {children && <p>{children}</p>}
      </div>
      {actions && <div className="page-header-actions">{actions}</div>}
    </header>
  );
}
