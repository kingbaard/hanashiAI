"use client";

import { X } from "lucide-react";
import { useId } from "react";
import { DictionarySearch } from "./DictionarySearch";

/** The dictionary beside the conversation, so the learner need not leave it. Kept mounted while
 * hidden, so a search is still there when it is opened again. */
export function DictionaryPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const id = useId();
  return (
    <section
      className="analysis-panel dictionary-panel"
      aria-labelledby={`${id}-h`}
      hidden={!open}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation(); // Esc here must not stop a hands-free conversation
        onClose();
      }}
    >
      <div className="analysis-head">
        <h2 id={`${id}-h`}>Dictionary</h2>
        <button
          type="button"
          className="quiet icon-button"
          aria-label="Close dictionary"
          title="Close"
          onClick={onClose}
        >
          <X aria-hidden="true" size={20} />
        </button>
      </div>
      <DictionarySearch />
    </section>
  );
}
