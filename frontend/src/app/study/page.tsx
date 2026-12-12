import { AppShell } from "@/components/layout/AppShell";
import { StudyView } from "@/features/study/StudyView";

export const metadata = { title: "Study · hanashiAI" };

export default function StudyPage() {
  return (
    <AppShell>
      <div className="page-head">
        <h1>Study</h1>
        <p className="muted">
          Your saved words and grammar: flashcards for words, short exercises for grammar.
        </p>
      </div>
      <StudyView />
    </AppShell>
  );
}
