import type { SessionScene } from "@/lib/api/client";

type Setting = NonNullable<SessionScene["setting"]>;
type Place = NonNullable<Setting["learner"]>;

/** Where the two characters are, as the scene manager last recorded it (ADR 022). */
export function SettingCard({ setting, furigana }: { setting: Setting | null; furigana: boolean }) {
  return (
    <section className="stage-setting" aria-label="Setting">
      <h3>Setting</h3>
      <div aria-live="polite">
        {setting?.together && setting.learner ? (
          <PlaceName place={setting.learner} furigana={furigana} />
        ) : setting?.learner || setting?.partner ? (
          <dl>
            <div>
              <dt>You</dt>
              <dd>
                <PlaceName place={setting.learner} furigana={furigana} />
              </dd>
            </div>
            <div>
              <dt>Partner</dt>
              <dd>
                <PlaceName place={setting.partner} furigana={furigana} />
              </dd>
            </div>
          </dl>
        ) : (
          <p className="muted">Not known yet</p>
        )}
      </div>
    </section>
  );
}

export function PlaceName({ place, furigana }: { place: Place | null; furigana: boolean }) {
  if (!place) return <span className="muted">Not known yet</span>;
  return (
    <p>
      <span className="place-ja" lang="ja">
        {place.ruby.map((r, i) =>
          furigana && r.reading ? (
            <ruby key={i}>
              {r.text}
              <rt>{r.reading}</rt>
            </ruby>
          ) : (
            r.text
          ),
        )}
      </span>{" "}
      <span className="place-en muted">{place.en}</span>
    </p>
  );
}
