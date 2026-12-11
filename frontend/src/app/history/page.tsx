import { AppShell } from "@/components/layout/AppShell";
import { HistoryView } from "@/features/sessions/HistoryView";

export const metadata = { title: "History · hanashiAI" };

export default function HistoryPage() {
  return (
    <AppShell>
      <div className="page-head">
        <h1>History</h1>
        <p className="muted">
          Open a conversation to continue it, or to review what you said and the feedback on it.
        </p>
      </div>
      <HistoryView />
    </AppShell>
  );
}
