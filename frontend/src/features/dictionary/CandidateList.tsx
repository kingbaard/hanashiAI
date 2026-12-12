import Link from "next/link";
import type { DictionaryCandidate, DictionaryProvenance } from "@/lib/api/client";
import { SaveSense } from "@/features/study/SaveSense";

/**
 * Dictionary candidates exactly as JMdict gives them (FR-074): headword and reading, then every
 * applicable sense in order with its part of speech and usage notes. Nothing is summarized or
 * chosen; React escapes all text. With ``saveTo``, each sense can be saved to that study list.
 */
export function CandidateList({
  candidates,
  saveTo,
}: {
  candidates: DictionaryCandidate[];
  saveTo?: { id: string; name: string } | null;
}) {
  return (
    <ol className="candidates">
      {candidates.map((c) => (
        <li key={c.entry_id} className="candidate">
          <p className="headword">
            <span lang="ja" className="headword-main">
              {c.writing ?? c.reading}
            </span>
            {c.writing && (
              <span lang="ja" className="muted">
                {" "}
                【{c.reading}】
              </span>
            )}
          </p>
          <ol className="senses">
            {c.senses.map((s) => (
              <li key={s.sense_index} value={s.sense_index}>
                {s.part_of_speech.length > 0 && (
                  <span className="pos">{s.part_of_speech.join(", ")} </span>
                )}
                {s.glosses.join("; ")}
                {s.usage_tags.length > 0 && (
                  <span className="muted"> ({s.usage_tags.join("; ")})</span>
                )}
                {saveTo && (
                  <>
                    {" "}
                    <SaveSense
                      listId={saveTo.id}
                      listName={saveTo.name}
                      entryId={c.entry_id}
                      senseIndex={s.sense_index}
                    />
                  </>
                )}
              </li>
            ))}
          </ol>
        </li>
      ))}
    </ol>
  );
}

/** Where dictionary facts come from (FR-076); a fixture is never presented as JMdict. */
export function SourceNote({ provenance }: { provenance: DictionaryProvenance }) {
  return (
    <p className="muted source-note">
      {provenance.is_fixture ? (
        <>Test data, not a real dictionary ({provenance.name}).</>
      ) : (
        <>
          Source: {provenance.name}, EDRDG, release {provenance.dataset_version}.{" "}
        </>
      )}
      <Link href="/sources">Sources and licence</Link>
    </p>
  );
}
