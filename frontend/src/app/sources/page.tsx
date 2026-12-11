import { AppShell } from "@/components/layout/AppShell";
import { DictionarySources } from "@/features/dictionary/DictionarySources";

export const metadata = { title: "Sources and licences · hanashiAI" };

export default function SourcesPage() {
  return (
    <AppShell>
      <div className="page-head">
        <h1>Sources and licences</h1>
      </div>
      <div className="narrow stack">
        <DictionarySources />
        <section className="panel stack" aria-labelledby="tokenizer-h">
          <h2 id="tokenizer-h">Word splitting and readings</h2>
          <p>
            Words, dictionary forms and furigana readings come from{" "}
            <a href="https://github.com/WorksApplications/sudachi.rs">SudachiPy</a> with the{" "}
            <a href="https://github.com/WorksApplications/SudachiDict">SudachiDict core</a>{" "}
            dictionary (Works Applications, Apache License 2.0). They are computed by the tokenizer,
            not checked by a person, and can be wrong, especially for names and rare words.
          </p>
        </section>
      </div>
    </AppShell>
  );
}
