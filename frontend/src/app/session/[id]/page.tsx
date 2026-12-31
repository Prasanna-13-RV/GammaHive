import { SessionView } from "@/components/session-view";

export default async function SessionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id);
  return <div className="page-stack">{valid ? <SessionView id={id} /> : <p className="research-error">That is not a valid run link.</p>}</div>;
}
