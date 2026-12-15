import type { ReactNode } from "react";
import { ScenarioArt } from "./ScenarioArt";

/**
 * Backdrops for where the partner is (ADR 022), behind the robot. Flat and decorative like the
 * scenario art (two colours from `data-scenario`; hidden from screen readers): the robot stands in
 * the middle, so the scenery keeps to the sides and the sky. A place is matched by words in its
 * English or Japanese name; one that matches nothing keeps the scenario's own art.
 */
export type PlaceKind =
  | "space"
  | "hospital"
  | "library"
  | "shrine"
  | "station"
  | "train"
  | "cafe"
  | "restaurant"
  | "office"
  | "classroom"
  | "nightlife"
  | "home"
  | "beach"
  | "mountain"
  | "park"
  | "shop"
  | "street";

// Most specific first: "hospital waiting room" is a hospital, not a home.
const KINDS: [PlaceKind, RegExp][] = [
  ["space", /\b(space|spaceship|rocket|moon)\b|宇宙|ロケット|月面/i],
  ["hospital", /\b(hospital|clinic|doctor'?s)\b|病院|医院|診療所|クリニック/i],
  ["library", /\b(library|bookshop|bookstore)\b|図書館|本屋|書店/i],
  ["shrine", /\b(shrine|temple)\b|神社|お?寺|神宮|寺院/i],
  ["station", /\b(station|platform|ticket gates?)\b|駅|改札|ホーム/i],
  ["train", /\b(train|subway|bus|tram|taxi)\b|電車|車内|バス|地下鉄|タクシー|新幹線/i],
  ["cafe", /\b(caf[eé]|coffee|tea ?room)\b|カフェ|喫茶|コーヒー/i],
  [
    "restaurant",
    /\b(restaurant|ramen|izakaya|diner|sushi|canteen|food stall)\b|レストラン|ラーメン|居酒屋|食堂|寿司|屋台|定食/i,
  ],
  ["office", /\b(office|meeting|workplace|desk)\b|オフィス|会社|会議|職場|事務所/i],
  ["classroom", /\b(school|classroom|university|campus|lecture)\b|教室|学校|大学|キャンパス/i],
  // A shopping street is a street, though its name has 店 and "shop" in it.
  ["street", /\bshopping (street|arcade)\b|商店街/i],
  [
    "nightlife",
    /\b(karaoke|bar|club|pub|arcade|game cent(er|re))\b|カラオケ|バー|クラブ|ゲームセンター|ゲーセン/i,
  ],
  [
    "home",
    /\b(home|house|apartment|flat|room|living|kitchen|bedroom)\b|家|部屋|自宅|リビング|アパート|台所/i,
  ],
  ["beach", /\b(beach|sea|ocean|harbou?r|port|coast)\b|海|浜|港/i],
  ["mountain", /\b(mountain|hut|snow|ski|forest|camp(site)?|hiking)\b|山|小屋|雪|森|キャンプ/i],
  ["park", /\b(park|garden|playground|river|riverside|lake|pond)\b|公園|庭|広場|川|河|湖|池/i],
  [
    "shop",
    /\b(shop|store|convenience|supermarket|mall|market)\b|コンビニ|スーパー|ショップ|デパート|店|市場/i,
  ],
  [
    "street",
    /\b(street|town|road|crossing|city|outside|downtown|shopping street)\b|通り|道|町|街|交差点|商店街/i,
  ],
];

export function placeKind(place: { ja: string; en: string } | null | undefined): PlaceKind | null {
  if (!place) return null;
  const text = `${place.en} ${place.ja}`;
  return KINDS.find(([, words]) => words.test(text))?.[0] ?? null;
}

const FLOOR = (
  <>
    <rect x="0" y="134" width="320" height="26" opacity="0.22" />
    <rect x="0" y="132" width="320" height="3" opacity="0.5" />
  </>
);

const ART: Record<PlaceKind, ReactNode> = {
  space: (
    <>
      <circle cx="60" cy="34" r="2.5" />
      <circle cx="96" cy="18" r="1.8" />
      <circle cx="250" cy="22" r="2.2" />
      <circle cx="284" cy="52" r="1.6" />
      <circle cx="132" cy="40" r="1.4" />
      <circle cx="268" cy="48" r="20" opacity="0.5" />
      <path className="art-line" opacity="0.6" d="M240 52c10-6 46-10 58-4" />
      <path opacity="0.3" d="M0 160V96q20-40 64-40h192q44 0 64 40v64Z" />
      <rect x="12" y="112" width="58" height="22" rx="5" opacity="0.6" />
      <path className="art-cut-line" d="M22 122h10M38 122h22" />
      <rect x="250" y="112" width="58" height="22" rx="5" opacity="0.6" />
      <path className="art-cut-line" d="M260 122h22M288 122h10" />
    </>
  ),
  hospital: (
    <>
      {FLOOR}
      <rect x="18" y="20" width="70" height="54" rx="4" opacity="0.16" />
      <path className="art-line" opacity="0.35" d="M53 20v54M18 47h70" />
      <rect x="236" y="22" width="44" height="44" rx="8" opacity="0.5" />
      <path className="art-cut" d="M252 30h12v10h10v12h-10v10h-12V52h-10V40h10Z" />
      <path opacity="0.45" d="M14 106h80v8H14zM20 114h6v20h-6zM82 114h6v20h-6z" />
      <path opacity="0.3" d="M232 98h72v36h-72z" />
      <path className="art-cut-line" d="M244 110h48" />
    </>
  ),
  library: (
    <>
      {FLOOR}
      <rect x="6" y="14" width="86" height="120" rx="3" opacity="0.3" />
      <rect x="228" y="14" width="86" height="120" rx="3" opacity="0.3" />
      <path
        className="art-line"
        opacity="0.5"
        d="M6 44h86M6 74h86M6 104h86M228 44h86M228 74h86M228 104h86"
      />
      <path
        d="M14 26h6v16h-6zM24 30h5v12h-5zM33 24h7v18h-7zM60 28h6v14h-6zM70 26h8v16h-8zM18 56h7v16h-7zM30 58h5v14h-5zM50 54h7v18h-7zM236 26h6v16h-6zM248 28h8v14h-8zM262 24h5v18h-5zM290 28h7v14h-7zM240 56h6v16h-6zM266 58h8v14h-8zM296 54h6v18h-6zM16 86h8v16h-8zM40 88h6v14h-6zM246 86h7v16h-7zM280 88h6v14h-6z"
        opacity="0.7"
      />
    </>
  ),
  shrine: (
    <>
      {FLOOR}
      <circle cx="262" cy="34" r="16" opacity="0.25" />
      <path d="M40 40h240v9H40z" />
      <path opacity="0.8" d="M52 56h216v7H52z" />
      <rect x="74" y="49" width="10" height="85" />
      <rect x="236" y="49" width="10" height="85" />
      <path opacity="0.35" d="M0 120q60-18 110-6v20H0zM320 120q-60-18-110-6v20h110z" />
    </>
  ),
  station: (
    <>
      {FLOOR}
      <rect x="0" y="28" width="320" height="10" opacity="0.4" />
      <rect x="22" y="38" width="6" height="96" opacity="0.5" />
      <rect x="292" y="38" width="6" height="96" opacity="0.5" />
      <rect x="226" y="48" width="74" height="26" rx="4" />
      <path className="art-cut-line" d="M236 61h30M276 57l6 4-6 4" />
      <circle cx="58" cy="62" r="16" opacity="0.6" />
      <path className="art-cut-line" d="M58 52v10l7 5" />
      <path opacity="0.3" d="M0 118h320v6H0z" />
    </>
  ),
  train: (
    <>
      <rect x="0" y="0" width="320" height="160" opacity="0.08" />
      <rect x="0" y="16" width="320" height="6" opacity="0.5" />
      <path
        className="art-line"
        opacity="0.45"
        d="M30 22v16a6 6 0 0 0 12 0M86 22v16a6 6 0 0 0 12 0M222 22v16a6 6 0 0 0 12 0M278 22v16a6 6 0 0 0 12 0"
      />
      <rect x="10" y="46" width="78" height="46" rx="8" opacity="0.25" />
      <rect x="232" y="46" width="78" height="46" rx="8" opacity="0.25" />
      <path className="art-line" opacity="0.4" d="M20 80l20-22M250 82l24-26" />
      <path opacity="0.45" d="M0 112h104v22H0zM216 112h104v22H216z" />
      <rect x="0" y="134" width="320" height="26" opacity="0.2" />
    </>
  ),
  cafe: (
    <>
      {FLOOR}
      <rect x="14" y="16" width="84" height="58" rx="6" opacity="0.16" />
      <path className="art-line" opacity="0.35" d="M56 16v58M14 45h84" />
      <path opacity="0.5" d="M232 14h70v8h-70z" />
      <path className="art-line" opacity="0.6" d="M246 22v14M288 22v14" />
      <path opacity="0.7" d="M236 36h20l-3 12h-14zM278 36h20l-3 12h-14z" />
      <path opacity="0.5" d="M222 104h80v7h-80zM258 111h8v23h-8z" />
      <path d="M248 92h14v12h-14z" />
      <path className="art-line" d="M262 96h4v4h-4" />
      <path className="art-line" opacity="0.5" d="M252 88c-2-4 2-6 0-10M258 88c-2-4 2-6 0-10" />
    </>
  ),
  restaurant: (
    <>
      {FLOOR}
      <path opacity="0.55" d="M0 18h112v12H0z" />
      <path opacity="0.35" d="M10 30h22v28H10zM44 30h22v28H44zM78 30h22v28H78z" />
      <circle cx="262" cy="44" r="14" opacity="0.7" />
      <path className="art-line" opacity="0.6" d="M262 20v10" />
      <path opacity="0.4" d="M240 58h44v6h-44z" />
      <path opacity="0.5" d="M206 106h108v8H206zM16 106h92v8H16z" />
      <path d="M228 92a12 8 0 0 0 24 0zM46 92a12 8 0 0 0 24 0z" />
      <path className="art-line" opacity="0.5" d="M236 86c-2-4 2-6 0-10M244 86c-2-4 2-6 0-10" />
    </>
  ),
  office: (
    <>
      {FLOOR}
      <rect x="14" y="16" width="96" height="62" rx="4" opacity="0.16" />
      <path className="art-line" opacity="0.35" d="M46 16v62M78 16v62M14 47h96" />
      <path opacity="0.5" d="M208 104h106v8H208zM300 112h6v22h-6zM216 112h6v22h-6z" />
      <rect x="236" y="74" width="40" height="28" rx="3" />
      <rect x="240" y="78" width="32" height="18" className="art-cut" />
      <path opacity="0.6" d="M252 102h8v2h-8z" />
      <rect x="272" y="30" width="34" height="34" rx="17" opacity="0.4" />
      <path className="art-cut-line" d="M289 38v9l6 4" />
      <path opacity="0.4" d="M14 116h40v18H14z" />
    </>
  ),
  classroom: (
    <>
      {FLOOR}
      <rect x="40" y="14" width="240" height="64" rx="4" opacity="0.4" />
      <rect x="46" y="20" width="228" height="52" className="art-cut" />
      <path
        className="art-line"
        opacity="0.5"
        d="M60 34h50M60 46h34M210 34l12 12M222 34l-12 12M240 52h20"
      />
      <path
        opacity="0.45"
        d="M8 104h70v8H8zM14 112h6v22h-6zM66 112h6v22h-6zM242 104h70v8h-70zM248 112h6v22h-6zM300 112h6v22h-6z"
      />
    </>
  ),
  nightlife: (
    <>
      <rect x="0" y="0" width="320" height="160" opacity="0.16" />
      {FLOOR}
      <circle cx="44" cy="26" r="6" />
      <circle cx="278" cy="20" r="5" opacity="0.7" />
      <circle cx="240" cy="40" r="4" opacity="0.5" />
      <path
        className="art-line"
        opacity="0.5"
        d="M44 32l-28 58M44 32l12 58M278 25l24 60M278 25l-20 60"
      />
      <rect x="230" y="70" width="70" height="44" rx="4" opacity="0.6" />
      <rect x="236" y="76" width="58" height="30" className="art-cut" />
      <path className="art-line" opacity="0.7" d="M244 86h30M244 96h20" />
      <path d="M30 96h8v38h-8z" opacity="0.5" />
      <circle cx="34" cy="92" r="7" />
    </>
  ),
  home: (
    <>
      {FLOOR}
      <rect x="16" y="18" width="78" height="60" rx="4" opacity="0.18" />
      <path className="art-line" opacity="0.35" d="M55 18v60M16 48h78" />
      <path opacity="0.4" d="M10 18h10v70H10zM90 18h10v70H90z" />
      <path opacity="0.5" d="M214 98h98v24h-98z" />
      <path opacity="0.7" d="M210 86h12v40h-12zM304 86h12v40h-12z" />
      <rect x="236" y="26" width="46" height="34" rx="3" opacity="0.5" />
      <rect x="241" y="31" width="36" height="24" className="art-cut" />
      <path opacity="0.5" d="M246 50l10-12 8 8 6-6 6 10z" />
    </>
  ),
  beach: (
    <>
      <circle cx="262" cy="36" r="18" opacity="0.5" />
      <path opacity="0.35" d="M0 98h320v20H0z" />
      <path
        className="art-line"
        opacity="0.5"
        d="M10 108q10-6 20 0t20 0M230 106q10-6 20 0t20 0t20 0"
      />
      <path opacity="0.25" d="M0 118h320v42H0z" />
      <path d="M40 128l4-70" className="art-line" />
      <path
        d="M44 56q-28 2-36 20 22-10 36-18zM44 56q26 0 34 18-20-10-34-16zM44 56q-6-16 12-26-4 14-12 26z"
        opacity="0.8"
      />
      <path opacity="0.6" d="M260 140a24 24 0 0 1 48 0z" />
    </>
  ),
  mountain: (
    <>
      <path opacity="0.3" d="M0 132l70-86 56 64 46-48 80 70z" />
      <path opacity="0.5" d="M58 61l12-15 13 15-6 4-7-5-6 5zM160 74l12-12 12 13-6 3-6-4z" />
      <path opacity="0.35" d="M180 132l70-56 70 56z" />
      <rect x="0" y="132" width="320" height="28" opacity="0.15" />
      <path d="M26 132l12-34 12 34zM290 132l10-28 10 28z" opacity="0.7" />
      <circle cx="104" cy="22" r="2" />
      <circle cx="220" cy="16" r="2" />
      <circle cx="160" cy="30" r="1.6" />
      <circle cx="280" cy="40" r="2" />
      <circle cx="40" cy="30" r="1.6" />
    </>
  ),
  park: (
    <>
      {FLOOR}
      <circle cx="270" cy="30" r="14" opacity="0.3" />
      <circle cx="44" cy="70" r="30" opacity="0.55" />
      <circle cx="70" cy="84" r="22" opacity="0.4" />
      <rect x="40" y="96" width="8" height="38" />
      <circle cx="282" cy="80" r="24" opacity="0.5" />
      <rect x="278" y="100" width="7" height="34" />
      <path
        opacity="0.6"
        d="M212 112h50v6h-50zM216 118h5v16h-5zM253 118h5v16h-5zM212 102h50v4h-50z"
      />
    </>
  ),
  shop: (
    <>
      {FLOOR}
      <path opacity="0.6" d="M0 12h320v12H0z" />
      <path className="art-cut-line" d="M20 18h60" />
      <rect x="6" y="34" width="100" height="100" opacity="0.18" />
      <path className="art-line" opacity="0.4" d="M6 62h100M6 90h100M6 118h100" />
      <path
        opacity="0.6"
        d="M14 48h12v12H14zM32 50h10v10H32zM50 46h14v14H50zM16 76h14v12H16zM40 74h12v14H40zM66 78h16v10H66zM20 104h12v12H20zM44 102h16v14H44z"
      />
      <path opacity="0.5" d="M214 92h100v42H214z" />
      <rect x="238" y="74" width="28" height="18" rx="3" />
      <path className="art-cut-line" d="M244 83h16" />
    </>
  ),
  street: (
    <>
      <rect x="0" y="134" width="320" height="26" opacity="0.2" />
      <path className="art-line" opacity="0.35" d="M40 147h30M110 147h30M180 147h30M250 147h30" />
      <path opacity="0.3" d="M0 134V52h44v-14h40v96zM230 134V40h44v20h46v74z" />
      <path
        className="art-cut"
        d="M12 64h10v10H12zM30 64h10v10H30zM56 52h10v10H56zM12 90h10v10H12zM56 80h10v10H56zM242 54h10v10h-10zM260 54h10v10h-10zM286 74h10v10h-10zM242 90h10v10h-10zM302 96h10v10h-10z"
      />
      <rect x="104" y="72" width="5" height="62" opacity="0.6" />
      <rect x="96" y="60" width="21" height="14" rx="7" opacity="0.6" />
    </>
  ),
};

/** The backdrop for a place, or the scenario's art when the place is not known or not matched. */
export function PlaceArt({
  place,
  scenario,
}: {
  place: { ja: string; en: string } | null | undefined;
  scenario: string;
}) {
  const kind = placeKind(place);
  if (!kind) return <ScenarioArt scenario={scenario} />;
  return (
    <svg
      // A new place mounts afresh, so it fades in (base.css) instead of snapping.
      key={kind}
      className="scenario-art place-art"
      data-place={kind}
      viewBox="0 0 320 160"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      {ART[kind]}
    </svg>
  );
}
