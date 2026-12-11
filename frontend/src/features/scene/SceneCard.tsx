"use client";

import type { SessionScene } from "@/lib/api/client";

type Restaurant = NonNullable<SessionScene["restaurant"]>;

export const STAGE_LABELS: Record<Restaurant["stage"], { en: string; ja: string }> = {
  seated: { en: "Just seated", ja: "来店" },
  ordering: { en: "Ordering", ja: "注文" },
  eating: { en: "Eating", ja: "食事" },
  paying: { en: "Paying", ja: "お会計" },
  leaving: { en: "Leaving", ja: "退店" },
};

const yen = (n: number) => `${n.toLocaleString("ja-JP")}円`;

/** The restaurant as the partner knows it: menu, the order and bill as recorded, the stage. */
export function SceneCard({ scene, open = true }: { scene: SessionScene | null; open?: boolean }) {
  const r = scene?.restaurant;
  if (!r) return null;
  const stage = STAGE_LABELS[r.stage];
  return (
    <details className="scene-card" open={open}>
      <summary>
        {scene.setting ? (
          "Menu and order" // the shop's name is under "Setting" (ADR 022)
        ) : (
          <span lang="ja">
            <ruby>
              {r.shop_name}
              <rt>{r.shop_reading}</rt>
            </ruby>
          </span>
        )}{" "}
        <span className="muted">
          · {stage.en} (<span lang="ja">{stage.ja}</span>)
        </span>
      </summary>
      <div className="scene-body">
        <table className="scene-menu" aria-label="Menu">
          <caption className="visually-hidden">Menu with prices, tax included</caption>
          <tbody>
            {r.menu.map((item) => (
              <tr key={item.id}>
                <th scope="row" lang="ja">
                  {item.reading === item.name ? (
                    item.name
                  ) : (
                    <ruby>
                      {item.name}
                      <rt>{item.reading}</rt>
                    </ruby>
                  )}
                </th>
                <td lang="ja">{yen(item.price)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="scene-order" aria-live="polite">
          <h3>Your order</h3>
          {r.order.length === 0 ? (
            <p className="muted">Nothing ordered yet.</p>
          ) : (
            <table aria-label="Your order">
              <tbody>
                {r.order.map((line) => (
                  <tr key={line.item_id}>
                    <th scope="row" lang="ja">
                      {line.name} ×{line.quantity}
                    </th>
                    <td lang="ja">{yen(line.line_total)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <th scope="row">
                    Total <span lang="ja">(合計)</span>
                  </th>
                  <td lang="ja">{yen(r.total)}</td>
                </tr>
              </tfoot>
            </table>
          )}
          {scene?.manager && (
            <p className="muted source-note">
              {scene.manager.is_fixture
                ? "Kept by the test scene manager (fixed rules, not a language model)."
                : `Kept by ${scene.manager.model_id}; may lag a moment behind the conversation.`}
            </p>
          )}
        </div>
      </div>
    </details>
  );
}

/** The partner wrapped up: offer to end the session; the learner can keep talking instead. */
export function WrapUpBanner({
  onEnd,
  onKeepTalking,
  busy,
}: {
  onEnd: () => void;
  onKeepTalking: () => void;
  busy: boolean;
}) {
  return (
    <div className="wrap-up" role="region" aria-label="Conversation finished">
      <p>
        <strong>Your partner wrapped up the conversation.</strong> The microphone is paused.
      </p>
      <div className="actions">
        <button type="button" className="primary" onClick={onEnd} disabled={busy}>
          End session
        </button>
        <button type="button" onClick={onKeepTalking} disabled={busy}>
          Keep talking
        </button>
      </div>
    </div>
  );
}
