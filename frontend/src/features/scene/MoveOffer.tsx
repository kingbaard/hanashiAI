import type { SessionScene } from "@/lib/api/client";
import { PlaceName } from "./SettingCard";

export type Offer = NonNullable<SessionScene["move_offer"]>;

/** The talk turned to going somewhere: the learner decides whether the two go (ADR 023). */
export function MoveOffer({
  offer,
  furigana,
  onAnswer,
  busy,
}: {
  offer: Offer;
  furigana: boolean;
  onAnswer: (go: boolean) => void;
  busy: boolean;
}) {
  return (
    <div className="wrap-up move-offer" role="region" aria-label="Go somewhere?">
      <div role="status">
        <strong>Would you like to go there?</strong>
        <PlaceName place={offer.place} furigana={furigana} />
      </div>
      <div className="actions">
        <button type="button" className="primary" onClick={() => onAnswer(true)} disabled={busy}>
          Go there
        </button>
        <button type="button" onClick={() => onAnswer(false)} disabled={busy}>
          Stay here
        </button>
      </div>
    </div>
  );
}
