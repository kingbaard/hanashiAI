import { AppShell } from "@/components/layout/AppShell";
import { DictionarySearch } from "@/features/dictionary/DictionarySearch";

export const metadata = { title: "Dictionary · hanashiAI" };

export default function DictionaryPage() {
  return (
    <AppShell>
      <div className="page-head">
        <h1>Dictionary</h1>
      </div>
      <div className="narrow stack">
        <DictionarySearch />
      </div>
    </AppShell>
  );
}
