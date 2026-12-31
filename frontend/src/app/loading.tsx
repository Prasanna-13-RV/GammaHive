export default function Loading() {
  return (
    <div className="page-loading" role="status" aria-live="polite">
      <span className="page-loading-bar" />
      <div className="page-loading-card" />
      <div className="page-loading-grid"><div /><div /><div /></div>
      <span className="sr-only">Loading…</span>
    </div>
  );
}
