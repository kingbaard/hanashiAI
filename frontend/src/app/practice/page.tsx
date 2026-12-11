import { AppShell } from "@/components/layout/AppShell";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";

export const metadata = { title: "Practice · hanashiAI" };

export default async function PracticePage({
  searchParams,
}: {
  searchParams: Promise<{ scenario?: string | string[] }>;
}) {
  const { scenario } = await searchParams;
  return (
    <AppShell>
      <div className="page-head">
        <h1>Start a conversation</h1>
        <p className="muted">Choose a situation and how your partner should speak.</p>
      </div>
      <NewSessionForm initialScenario={typeof scenario === "string" ? scenario : undefined} />
    </AppShell>
  );
}
