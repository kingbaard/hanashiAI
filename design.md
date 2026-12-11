# hanashiAI — Design System

> **Design direction:** Contemporary Japanese warmth  
> **Status:** Proposed v1 · UI/UX implementation specification

## 1. Product vision

hanashiAI is a browser-first Japanese conversation practice application. It should help learners develop the confidence to communicate with natural Japanese speakers through realistic, responsive conversation, rather than make them feel as though they are completing a worksheet or prompting a generic chatbot.

**Brand promise:** Find your voice in Japanese.  
**Japanese brand line:** 日本語で、話そう。

The interface should feel like an inviting, contemporary Japanese conversation studio: warm, composed, expressive, and focused. Use the restraint of Japanese editorial design and the approachability of a modern consumer application. The visual identity should support meaningful learning without looking childish, clinical, or corporate.

This document is the source of truth for presentation and interaction design. Existing product requirements, feature availability, accessibility, and application behavior take precedence over illustrative examples here. Do not change backend contracts or add unimplemented features solely to match a mockup.

### Design principles

1. **Conversation first.** The partner, turn-taking, and speaking controls are the most important elements during practice.
2. **Warmth without clutter.** Use warm paper-like surfaces, restrained color, generous spacing, and selective illustrations.
3. **Learning without interruption.** Make correction, translation, and dictionary tools available without continuously disrupting a conversation.
4. **Personality without spectacle.** Give partners a sense of presence through expression and subtle motion rather than distracting effects.
5. **Japanese without stereotypes.** Draw on contemporary typography, packaging, stationery, and editorial layouts. Do not decorate every surface with sakura, torii, flags, kanji, or anime imagery.
6. **Clarity over novelty.** Every interactive element must communicate its purpose, state, and availability.

## 2. Brand identity

- Write the name as **hanashiAI**. Never use Hanashi AI, HanashiAI, or HANASHIAI in the wordmark.
- The wordmark uses lowercase `hanashi` in Ink, with `AI` in Vermilion (or their dark-theme equivalents).
- Suggested symbol: a rounded speech mark containing three dots, with a simple asymmetric tail. It must remain recognizable at 16–24 px. Treat this as a provisional mark until a dedicated logo is approved.
- The product voice is calm, encouraging, specific, and adult-oriented. Avoid exaggerated congratulations, anthropomorphic claims that an AI partner is a real person, and language that shames learners.
- English interface copy uses sentence case. Japanese is genuine content, not a decorative texture.

## 3. Color system

### 3.1 Semantic tokens

Implement all colors as semantic tokens. Components must not contain hardcoded theme colors. Light mode is the default visual direction; dark mode must receive equal functional coverage and respect the system preference unless the user overrides it.

| Token | Light | Dark | Intended use |
| --- | --- | --- | --- |
| `--canvas` | `#F8F5EF` | `#191E28` | Page background (Washi) |
| `--surface` | `#FFFEFB` | `#242B38` | Cards, menus, content panels |
| `--surface-raised` | `#FFFFFF` | `#2E3746` | Dialogs, raised surfaces |
| `--surface-muted` | `#EFEAE1` | `#303846` | Recessed regions, neutral chips |
| `--text` | `#242C3B` | `#F3EEE7` | Primary content (Ink) |
| `--text-muted` | `#596273` | `#B4BDCB` | Secondary content |
| `--border` | `#E4DED4` | `#414B5C` | Decorative separators |
| `--border-control` | `#8C867C` | `#8490A3` | Essential control outlines |
| `--primary` | `#B43F35` | `#FF9A88` | Vermilion: primary actions and brand |
| `--primary-hover` | `#97332B` | `#FFB1A3` | Primary hover |
| `--on-primary` | `#FFFFFF` | `#321A18` | Text/icons on primary |
| `--primary-subtle` | `#F7E4DF` | `#482D2C` | Selected or highlighted surfaces |
| `--accent` | `#364D78` | `#A8C0F4` | Indigo: links and learning tools |
| `--accent-subtle` | `#E7EDF8` | `#303D58` | Partner messages, information |
| `--success` | `#28664D` | `#8FD5B2` | Matcha: success and strengths |
| `--success-subtle` | `#E4EFE6` | `#243E34` | Positive feedback surface |
| `--warning` | `#805014` | `#F3C47F` | Amber: suggestions and uncertainty |
| `--warning-subtle` | `#FAEED8` | `#493922` | Suggestion surface |
| `--danger` | `#A32D42` | `#FF9EAD` | Actual error or destructive action |
| `--danger-subtle` | `#F9E4E8` | `#4C2B37` | Error surface |
| `--focus` | `#364D78` | `#A8C0F4` | Keyboard focus outline |

### 3.2 Color usage

- Approximately 75% warm neutral surfaces, 20% tinted or secondary surfaces, and 5% strong accent color is a useful heuristic, not a hard ratio.
- Vermilion is reserved for the main action in a region (start, resume, speak) and selected navigation accents. It is not the default color for every icon.
- Indigo represents exploration, dictionary tools, contextual information, and partner-related elements.
- Matcha marks demonstrated strengths, completed milestones, or successful operations.
- Amber marks learning suggestions or uncertain speech recognition; danger red marks genuine errors, not normal learner mistakes.
- Category illustrations may use additional muted palette colors: dusty teal `#527C80`, clay `#B97858`, and lilac `#8D80B1`. These are decorative colors, not assumed accessible foregrounds.
- No random colors, rainbow gradients, pure-black page backgrounds, or bright full-screen backgrounds during practice.
- Backgrounds may use a subtle paper texture on the dashboard or scenario browser only. Avoid textures behind long text. No gradient is required for the identity.

### 3.3 Accessibility

Target WCAG 2.2 AA: 4.5:1 for normal text, 3:1 for qualifying large text and meaningful non-text controls/states. Use explicit labels/icons alongside color. Decorative borders are not suitable as the sole visible boundaries of input controls.

Calculated light-mode reference contrast ratios: Ink on Washi 12.88:1; muted text on Washi 5.64:1; white on Vermilion approximately 5.69:1; Indigo on Washi 7.75:1. Dark-mode primary foreground/background approximately 7.89:1. These checks cover selected pairs only; audit all rendered combinations, focus indicators, tinted surfaces, and overlays before release.

### 3.4 Midnight Indigo — dark theme direction

The dark theme should feel like the same Japanese conversation studio after sunset. Use deep indigo/slate instead of black, warm off-white instead of stark white, and lighter versions of the brand accents. Raise surfaces by lightening their fill rather than relying on heavy shadows. Avoid neon outlines and glowing text. Keep illustrations subdued; reserve soft vermilion for the main action.

| Role | Name | Dark value |
| --- | --- | --- |
| Canvas | Midnight Indigo | `#191E28` |
| Surface | Deep Slate | `#242B38` |
| Raised surface | Evening Blue | `#2E3746` |
| Primary text | Moonlit Washi | `#F3EEE7` |
| Secondary text | Silver Mist | `#B4BDCB` |
| Primary action | Soft Vermilion | `#FF9A88` |
| Learning tools | Moonlight Indigo | `#A8C0F4` |
| Positive feedback | Jade Green | `#8FD5B2` |
| Suggestions | Amber Lantern | `#F3C47F` |
| Errors | Muted Sakura | `#FF9EAD` |

### 3.5 Scenario color pairs

Use the foreground/background pairs for illustration accents and category labels. Keep ordinary card body text on the standard surface. Define these as theme tokens rather than hardcoding colors in individual scenario cards.

| Scenario | Light foreground | Light background | Dark foreground | Dark background |
| --- | --- | --- | --- | --- |
| Free conversation | `#364D78` | `#E7EDF8` | `#A8C0F4` | `#303D58` |
| Restaurant / café | `#94543C` | `#F3DFD4` | `#E5AD92` | `#47352E` |
| Travel | `#38676A` | `#DDEBE8` | `#9BCDCB` | `#283E42` |
| Work / school | `#655482` | `#E8E3F1` | `#C4B5E3` | `#39334C` |
| Everyday life | `#28664D` | `#E4EFE6` | `#8FD5B2` | `#243E34` |

### 3.6 Dark theme contrast reference

Calculated WCAG relative luminance contrast for the following solid color pairs (rounded to two decimals). These checks do not replace testing the rendered interface, including opacity, focus, hover, and disabled states.

| Use | Foreground | Background | Contrast |
| --- | --- | --- | --- |
| Primary action | `#321A18` | `#FF9A88` | 7.89:1 |
| Primary text | `#F3EEE7` | `#191E28` | 14.47:1 |
| Secondary text | `#B4BDCB` | `#242B38` | 7.50:1 |
| Partner message | `#A8C0F4` | `#303D58` | 5.95:1 |
| Learner message | `#FF9A88` | `#482D2C` | 6.06:1 |
| Success | `#8FD5B2` | `#243E34` | 6.80:1 |
| Suggestion | `#F3C47F` | `#493922` | 6.88:1 |
| Error | `#FF9EAD` | `#4C2B37` | 6.29:1 |
| Control border | `#8490A3` | `#242B38` | 4.40:1 |
| Café | `#E5AD92` | `#47352E` | 5.90:1 |
| Travel | `#9BCDCB` | `#283E42` | 6.45:1 |
| Work | `#C4B5E3` | `#39334C` | 6.32:1 |
| Everyday | `#8FD5B2` | `#243E34` | 6.80:1 |
| Free conversation | `#A8C0F4` | `#303D58` | 5.95:1 |

## 4. Typography

Use **Inter** (or the project's existing comparable UI sans serif) for Latin text, and **Noto Sans JP** for Japanese. Noto Serif JP is optional for prominent editorial Japanese headings, never for small controls or full transcripts. Use system fallbacks if fonts cannot load; self-host and subset fonts if appropriate to the deployment.

```css
--font-ui: "Inter", "Noto Sans JP", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
--font-japanese: "Noto Sans JP", "Hiragino Kaku Gothic ProN", "Yu Gothic", Meiryo, sans-serif;
--font-editorial-ja: "Noto Serif JP", "Yu Mincho", serif;
```

| Role | Size | Weight | Line height |
| --- | --- | --- | --- |
| Display heading | 36–44 px | 600–700 | 1.15–1.25 |
| Page heading | 28–32 px | 600 | 1.25 |
| Section heading | 20–24 px | 600 | 1.4 |
| Card title | 16–18 px | 600 | 1.4 |
| Body and controls | 15–16 px | 400–500 | 1.55 |
| Japanese conversation | 18–20 px | 400 | 1.8 |
| Translation | 14–16 px | 400 | 1.6 |
| Metadata | 12–14 px | 400–500 | 1.5 |

Use rem units in implementation; preserve text zoom. Apply `lang="ja"` to Japanese content. Do not add arbitrary letter spacing to Japanese. Permit natural Japanese line breaking; do not force breaks inside Latin words. Use semantic `<ruby>` and `<rt>` for optional furigana. Give ruby text room above the base text (increase line height when necessary). Do not render romaji by default; offer it as a learner preference only if supported.

## 5. Layout, spacing, and surfaces

- Base spacing scale: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 80 px.
- Radius scale: 8 px for compact controls; 12 px for inputs and buttons; 16 px for cards; 20–24 px for large feature panels. Fully rounded pills are for compact tags and genuinely circular controls, not every component.
- Cards: a subtle border, minimal shadow when elevation matters. Example light shadow `0 4px 16px rgba(36,44,59,0.06)`.
- Desktop content maximum width: 1280 px; readable prose/transcripts should generally remain under 75 Latin characters per line or approximately 35–45 Japanese characters where practical.
- Desktop shell: 232–248 px left navigation, flexible main content, optional 320–360 px contextual panel.
- At widths under 1100 px, collapse the contextual panel into a drawer or tabs. Under 768 px, use one-column layouts and compact mobile navigation. Breakpoints are design guidance, not assumptions about existing CSS.
- Keep main content independent from the viewport width with `min-width: 0` in flex/grid children. No horizontal page scrolling at 320 CSS px.
- Use whitespace, hierarchy, and tinted sections before adding card containers. Do not place a card inside a card unless the nested surface has a distinct function.
- Maintain minimum 44 × 44 CSS px touch targets where practical, including microphone and playback controls. Account for safe areas on mobile.

## 6. Navigation and information architecture

Proposed destinations (map them onto existing routes; only expose destinations backed by working functionality):

| Destination | Purpose |
| --- | --- |
| Home | Resume practice, discover a scenario, see recent activity |
| Practice | Choose free conversation or a structured scenario |
| History | Revisit previous conversations and analyses |
| Vocabulary | Review saved words and dictionary entries, if supported |
| Settings | Language level, speech preferences, accessibility, privacy |

Use a restrained left rail on desktop. Active navigation has a light primary tint, colored icon, text emphasis, and a visible selection cue. Avoid saturated backgrounds across the whole sidebar. On mobile, a compact bottom navigation or existing equivalent is appropriate outside an active session. In a live conversation, prioritize session controls over global navigation; provide a visible back/exit action and handle unsaved session data appropriately.

## 7. Screen specifications

### 7.1 Home dashboard

The dashboard should answer: **What can I practice right now?**

- A small greeting and page title; avoid a giant generic hero that pushes useful content below the fold.
- One distinctive feature panel: resume an unfinished session, or start a recommended conversation if none exists. Show a clear primary action and one concise description. Recommendation must reflect available data or be explicitly labeled a general suggestion.
- Quick access to free conversation, structured scenarios, and recent sessions.
- Scenario previews in a responsive grid of two or three columns on desktop; single column on small screens.
- Optional progress strip: time practiced, conversations completed, or saved vocabulary. Show only metrics actually recorded. Do not invent proficiency scores, streaks, or goals.
- Empty history should offer a first practice session, not display a blank table.

### 7.2 Scenario browser and setup

Use compact illustrated editorial cards that convey setting and intent before the user reads the description. Suggested visual treatments:

| Scenario | Decorative motif | Color treatment |
| --- | --- | --- |
| Free conversation | Two overlapping speech shapes | Soft indigo |
| Restaurant / café | Cup, counter or menu illustration | Warm clay |
| Travel | Train window or street sign | Dusty teal |
| Work / school | Notebook and desk | Muted lilac |
| Everyday life | Shopping basket or neighborhood | Soft green |

Use actual available scenario types. Cards contain title, concise description, optional difficulty/register tags, and a single entry action. Illustrations should occupy roughly the top third, use a common line weight and visual style, and be decorative if the title already provides the meaning. Do not use stock photos for every card or unrelated generated imagery.

Session setup prioritizes proficiency, scenario, register, and partner choice. Expose only supported options, e.g., beginner/intermediate/advanced and casual/polite/business/Kansai dialect where available. Keep learning difficulty distinct from speech register or dialect. Hide implementation details such as model selection and LoRA adapter identifiers behind advanced settings unless needed for testing. Show unavailable combinations with a clear explanation instead of silently falling back to a different experience.

### 7.3 Live conversation — primary product surface

The user should feel they are speaking with a responsive conversation partner, not sending prompts to an LLM.

Desktop composition:

```text
┌─────────────────────────────────────────────────────────────────┐
│ ← Practice    At a café · Beginner             End conversation │
├──────────────────────────┬──────────────────────────────────────┤
│                          │ Conversation                         │
│        Partner avatar    │                                      │
│          みさき          │ こんにちは！今日は何にしますか？     │
│       Café employee      │ [play] [translation]                 │
│                          │                                      │
│      ● Ready to listen   │          アイスコーヒーをください。   │
│                          │                                      │
│                          │ Optional help / current transcript   │
├──────────────────────────┴──────────────────────────────────────┤
│             [Hint]    [ Microphone ]    [Keyboard]              │
└─────────────────────────────────────────────────────────────────┘
```

- Show the scenario name, partner name/role, and relevant session status. Keep ending the conversation clearly separate from the microphone.
- Voice mode: use a focused partner stage with optional transcript alongside it. Text-only mode: prioritize the transcript with a compact partner header. On phones, collapse the stage to a small header when the transcript or keyboard needs room.
- The partner stage uses a warm neutral or indigo-tinted background, a restrained visual setting, and a centered avatar. Keep it usable without any avatar assets.
- The transcript uses partner messages on the left, learner messages on the right. Partner tint: `--accent-subtle`; learner tint: `--primary-subtle`; both use `--text` for body content. Identify speakers through labels or other accessible semantics, not position or color alone.
- Japanese is primary; translations, furigana, and explanations are progressive disclosure. Preserve the original Japanese alongside any translation. Word-level lookup should be available without forcing a mode switch if supported.
- Group consecutive utterances from the same speaker where meaningful. Avoid turning every streaming chunk or brief aizuchi into a separate oversized card.
- Show streaming partial STT as provisional; visually differentiate it from committed transcript. Do not conflate STT guesses with learner errors. If confidence metadata is not available, do not manufacture it.
- Autoscroll only while the user is near the bottom; otherwise show a jump-to-latest control. Do not steal keyboard focus or move the viewport on every streamed token.
- Keep controls stable as the voice state changes. If barge-in/aizuchi is supported, make interruptibility explicit without covering the conversation with a modal or confusing an acknowledgment with a new turn.
- Hints and translation are available on demand. Default to delayed feedback; allow a supported explicit coaching mode to give inline feedback without making every natural variation a mistake.
- When ending, confirm only when there is meaningful risk of lost progress or accidental termination. If the partner ends the conversation, show a clear contextual explanation and the option to review or start another session.

### 7.4 Voice controls and state model

One prominent microphone control, with secondary buttons for keyboard, hint, mute, and replay as appropriate to capabilities. Default mic diameter: 64–72 px on mobile, 72–80 px on desktop; ensure visible text status and action labels. Use the real audio/session state as the source of truth.

| State | Visual treatment | Example status | Primary action |
| --- | --- | --- | --- |
| Connecting | Neutral with subtle progress | Connecting… | Cancel if available |
| Ready / idle | Vermilion microphone | Ready to speak | Start speaking |
| Listening / recording | Vermilion ring and optional level meter | Listening… | Stop or mute as appropriate |
| Processing | Indigo indicator | Preparing a reply… | Cancel if supported |
| Partner speaking | Indigo avatar emphasis | Partner is speaking | Interrupt if supported |
| Muted | Neutral with mic-off icon | Microphone muted | Unmute |
| Permission denied | Error message with recovery | Microphone access is off | Enable mic / type instead |
| Reconnecting | Amber, non-blocking | Reconnecting… | Retry or exit |
| Ended | Neutral | Conversation ended | View review |

This table is a presentation contract, not a prescribed transport state machine. Map existing states faithfully; full-duplex systems may listen and play audio simultaneously, and should display both statuses. Only show a recording indicator while microphone capture actually occurs. Never imply access, recording, or deletion that has not happened. Do not generate a fake waveform; drive it from real audio when available or use a static state icon. Always offer a text alternative when technically available.

### 7.5 Conversation review and reply analysis

Separate reflection from live practice. Reuse the application's existing conversation and reply-analysis tabs where present.

- **Overview:** session context, a concise summary, demonstrated strengths, and a small number of actionable improvement suggestions.
- **Conversation:** full chronological transcript; preserve speaker identity, playback availability, and contextual lookup.
- **Reply analysis:** select an individual learner reply and show original text, suggested phrasing, explanation, and optional alternatives appropriate to level/register.
- **Vocabulary:** contextual words and expressions, readings, meanings, and save actions if supported.

Use restrained matcha for strengths and amber for constructive suggestions. Reserve red for meaningful errors; do not mark stylistic differences as grammar failures. Use clear category labels such as grammar, meaning, naturalness, register, or pronunciation (only when the system actually has pronunciation evidence). Display uncertainty when relevant. Do not fabricate a numerical fluency score or imply a validated proficiency assessment.

For before/after comparisons, preserve the original learner text, use inline accessible highlights with legends, and provide a short reason. Allow the learner to choose a different valid expression. On mobile, use stacked comparison panels instead of squeezed side-by-side columns.

Example tone (illustrative, not generated assessment):

> **More natural option**  
> 昨日は友達と映画を見に行きました。  
> Use と to express doing an activity together with someone. Your intended meaning was clear.

### 7.6 Dictionary and vocabulary

Use a right-side contextual drawer on desktop and bottom sheet or dedicated panel on mobile. A dictionary lookup should preserve the conversation context and audio state rather than navigating away unexpectedly.

Suggested entry order: headword → reading → part of speech → contextual meaning → other senses → example sentences → pronunciation (if available) → save action (if supported). Visually distinguish meanings sourced from the dictionary from model-generated contextual explanations. Use real dictionary data, not invented definitions or pitch-accent patterns. Avoid forcing translations, readings, or romaji into every transcript line.

### 7.7 Settings and onboarding

Use conventional labeled form controls and logical sections. Suggested sections: learning preferences, audio, appearance, accessibility, and privacy. Explain microphone permissions before requesting them; request them only when needed. Make optional proficiency selection reversible. Avoid a lengthy onboarding questionnaire; allow a learner to start a session quickly.

## 8. Avatar, illustrations, and iconography

- Use a small, friendly robot as an initial conversation partner visual if appropriate to the existing product. A rounded, compact head, readable eyes, and limited expression set can avoid costly lip synchronization. Other partner types can be added later without redesigning the layout.
- Partner identity may vary by name, role, voice, and selected visual attributes. Do not imply the persona is a real human or infer demographic attributes from speech.
- Expression states: neutral, listening, thinking, speaking, friendly acknowledgment, and contextual concern. Expressions should reflect the actual session state, not random animation or invented emotional certainty.
- Use a consistent illustration language: flat shapes, limited palette, light editorial detail, no heavy outlines or glossy 3D gradients. Reuse SVG artwork where possible; decorative artwork should be hidden from assistive technology.
- Use one icon library (e.g., Lucide if compatible with the current stack). Standard 20–24 px outlines; consistent stroke width; filled or tinted active states only where helpful. Pair unfamiliar icons with text and give every icon-only control an accessible name.
- Do not use emoji as the default application icon set. Avoid avatar animations that obstruct transcript reading or compete with speaking controls.

## 9. Reusable components

| Component | Specification |
| --- | --- |
| Primary button | Vermilion fill, on-primary text, 12 px radius, 44–48 px minimum height; clear hover, active, focus, disabled, and loading states |
| Secondary button | Surface with Indigo text and control outline; no competing saturated fill |
| Text button | Indigo label, underline for navigational links; visible focus |
| Scenario card | 16 px radius, decorative illustration, title, description, optional tags, one accessible interactive target |
| Partner card | Avatar, name, role, optional voice preview and selected state |
| Tag | Compact tinted background; semantic label; avoid pill clutter |
| Tabs | Text labels, visible underline or selected state; keyboard accessible; horizontal scrolling only within tab bar if required |
| Transcript turn | Speaker, original text, optional timestamp, expandable learning actions; streaming state supported |
| Feedback item | Category, original text, suggestion, short explanation, and confidence/uncertainty only if supported |
| Dictionary drawer | Heading, lookup content, close button, loading/empty/error states, restore focus on close |
| Toast / inline alert | Brief operational feedback, not the only place for critical errors; actionable recovery |
| Dialog | Raised surface, clear title, primary and cancel actions; focus trap and focus restoration |
| Empty state | Small illustration or icon, plain explanation, one useful next action |

Inputs and buttons require visible `:focus-visible` treatment, e.g., 2 px focus outline with 3 px offset. Disabled controls must not appear active; explain why an important action is unavailable. Preserve labels during loading wherever possible and prevent duplicate submissions.

## 10. Motion and responsiveness

- Standard durations: 120 ms micro-interactions, 180–240 ms transitions, up to 300 ms panel changes. Use ease-out for entrances and simple opacity/transform changes rather than layout thrashing.
- The partner may blink or shift subtly; no large perpetual bouncing, spinning, pulsing, or camera motion. Mic activity indicators should be limited to the relevant state.
- Respect `prefers-reduced-motion`: remove nonessential animation, smooth scrolling, and animated avatar motion; keep necessary status information visible statically.
- Optimize for a smooth streaming experience. Do not remount the entire conversation UI for each token, and avoid animation-induced layout shifts. Load scenario artwork lazily, and do not block the conversation on avatar or font assets.
- Support mobile soft keyboards and safe-area insets. Use dynamic viewport units with sensible fallbacks; keep the mic/input reachable without overlapping transcript content.

## 11. Accessibility and internationalization

- Target WCAG 2.2 AA. Test both themes, high contrast settings, keyboard-only use, screen readers, 200% text zoom, and reflow at 320 CSS px.
- Use semantic landmarks, headings, form labels, accessible names, and native controls where possible.
- Do not announce every streamed token to screen readers. Announce completed turns and meaningful status changes using a controlled, polite live region; urgent errors may use an alert. Prevent duplicate announcements from transcript and status regions.
- Color, sound, animation, and avatar expression must never be the sole indicator of a critical state. Provide text equivalents for audio when available and a keyboard-based practice option if supported.
- Preserve Japanese text, punctuation, ruby markup, IME composition, selection, and Unicode. Never submit text while the IME is composing (`isComposing` or equivalent); test Enter and candidate selection. Use language-aware labels and document language settings.
- Externalize user-visible strings. Allow English/Japanese label length differences without clipped controls.
- Keep touch targets and focus visibility reliable even in dense transcripts and drawers.

## 12. Implementation guidance

### Suggested architecture (adapt to existing codebase)

```text
styles/
  tokens.css        # Color, spacing, type, radius, motion and theme tokens
  globals.css       # Base styles, language-aware typography, focus behavior
components/
  ui/               # Reusable primitive components
  layout/           # Navigation, app shell, responsive panels
  conversation/     # Partner stage, transcript, mic controls
  scenarios/        # Scenario cards and setup
  review/           # Conversation and reply analysis
  vocabulary/       # Contextual dictionary and saved words
```

Use existing styling infrastructure. If Tailwind is present, map its theme utilities to CSS variables rather than introducing a parallel stylesheet of hardcoded values. If a component library is already in use, theme it rather than replacing it without cause. Preserve existing routes, data contracts, streaming logic, session persistence, and audio handling. Reuse accessible primitives and shared components. Keep theming independent from model or adapter selection.

Example token integration:

```css
:root {
  color-scheme: light;
  --canvas: #F8F5EF;
  --surface: #FFFEFB;
  --text: #242C3B;
  --text-muted: #596273;
  --primary: #B43F35;
  --on-primary: #FFFFFF;
  --accent: #364D78;
  --focus: #364D78;
  --radius-control: 12px;
  --radius-card: 16px;
}
[data-theme="dark"] {
  color-scheme: dark;
  --canvas: #191E28;
  --surface: #242B38;
  --text: #F3EEE7;
  --text-muted: #B4BDCB;
  --primary: #FF9A88;
  --on-primary: #321A18;
  --accent: #A8C0F4;
  --focus: #A8C0F4;
}
body { background: var(--canvas); color: var(--text); }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; }
```

The snippet is deliberately partial; implement the full token table and scenario pairs. A complete standalone color-token stylesheet is provided in `theme-colors.css`. Resolve system preference and any saved override before first paint using a method appropriate to the framework. Avoid flash of incorrect theme and hydration mismatches. If using a class instead of `data-theme`, keep one theme selector convention throughout.

### Implementation order

1. Audit existing screens/components and route structure. Inventory audio states and learning features before modifying the UI. Capture baseline screenshots and verify core flows.
2. Implement tokens, theme switching, typography, reusable primitives, and application shell. Remove legacy hardcoded black/white styling incrementally.
3. Redesign the live conversation experience, preserving functional streaming, turn-taking, microphone permissions, and text fallback.
4. Redesign home and scenario setup with the new illustration and card system.
5. Apply the system to conversation/reply analysis, dictionary, settings, and history. Expose only implemented features.
6. Add responsive refinements, optional avatar expressions, empty/error/loading states, and reduced-motion behavior.
7. Validate against acceptance criteria, compare screenshots, and report deviations or remaining work.

## 13. Acceptance criteria

- [ ] Light mode has a coherent warm identity, not a generic monochrome dashboard with a colored button.
- [ ] Dark mode uses the same semantic color hierarchy and is not simply inverted light mode.
- [ ] All primary screens use shared typography, spacing, semantic color tokens, controls, and navigation patterns.
- [ ] The live conversation screen has one clear primary interaction and visible, accurate voice states; no new interruptions or regressions in voice/text flows.
- [ ] Conversation and reply-analysis functionality, dictionary integration, and supported level/register settings are preserved.
- [ ] Japanese text, furigana, and IME composition render and behave correctly.
- [ ] Mobile layouts at 320, 390, and 768 px and desktop layouts at 1280 and 1440 px remain readable and usable; keyboard opening does not obscure primary controls.
- [ ] Keyboard focus, screen-reader announcements, contrast, reduced motion, and touch target sizes have been tested.
- [ ] Loading, empty, permission denied, disconnected, and error states are handled without fabricated data.
- [ ] No unimplemented feature is presented as working. No unrelated backend or model changes are bundled with the visual redesign.
- [ ] Before/after screenshots cover at least home, scenario setup, live session, review, and settings in both themes where those screens exist.

## 14. Anti-patterns

Do not use generic chatbot clone layouts, pure white/pure black page canvases, arbitrary gradients, extensive glassmorphism, uniform rounded cards for every section, oversized marketing headings inside practice, excessive pill badges, decorative Japanese writing, constant correction popups, fake progress indicators, or gamification that creates pressure to maintain a streak. Do not redesign functional architecture just to implement visual styling.

## 15. Open design decisions

The chosen palette, wordmark, robot illustration direction, and layout are proposals, not previously approved brand assets. The current repository and rendered UI have not been inspected for this specification. Confirm the existing framework, navigation, feature coverage, microphone/session behavior, and assets during implementation. Partner art, a final logo, exact screen layouts, and any new product features may be refined separately. This document defines a coherent starting point while leaving those implementation decisions adaptable.
