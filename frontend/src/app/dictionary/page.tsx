import { SiteHeader } from "@/components/SiteHeader";
import { DictionarySearch } from "@/features/dictionary/DictionarySearch";

export const metadata = { title: "Dictionary · hanashiAI" };

export default function DictionaryPage() {
  return (
    <>
      <SiteHeader />
      <main id="main" className="narrow stack">
        <h1>Dictionary</h1>
        <DictionarySearch />
      </main>
    </>
  );
}
