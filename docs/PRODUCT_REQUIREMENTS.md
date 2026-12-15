# hanashiAI — Product Requirements Document

**Version:** 0.4 (draft), amended by ADR 002 on December 2, 2026  
**Date:** November 23, 2026  
**Status:** Proposal for implementation  
**Scope:** Japanese AI conversation practice; no audio pronunciation assessment

> **MVP demo amendment ([ADR 005](adr/005-prioritize-live-conversation.md)):** live conversation is prioritized: **FR-119 (hands-free end-of-turn detection) and FR-117 (streamed replies) are P0** for the MVP demo, delivered in milestone M3.5 before transcript editing. Barge-in is added as FR-121 (P1).
>
> **MVP demo amendment ([ADR 004](adr/004-local-asr-tts-for-mvp-demo.md)):** ASR and TTS may likewise run locally (faster-whisper server, VOICEVOX Engine) behind `SpeechRecognizer`/`SpeechSynthesizer`. Read "hosted ASR/TTS" below as "ASR/TTS behind the adapter, hosted or local". The FR-101 notice still appears before the first recording.
>
> **MVP demo amendment ([ADR 003](adr/003-local-conversation-llm-for-mvp-demo.md)):** the fast conversation model may be served locally (Ollama on the developer's GPU) through a generic OpenAI-compatible adapter. "Hosted conversation LLM" below should be read as "conversation LLM behind `ConversationModel`, hosted or local".
>
> **MVP demo amendment ([ADR 002](adr/002-defer-authentication-for-mvp-demo.md)):** user accounts and authentication are **deferred**. The MVP demo runs as a single built-in demo user with no sign-in, and is intended for localhost or a private network. Requirements marked *Deferred (ADR 002)* below are not part of the MVP demo's P0. They return to P0 when authentication is re-enabled.

**Product thesis:** Enable learners to practice spoken Japanese naturally and receive trustworthy, contextual feedback without treating speech-recognition errors as language mistakes.


# 1. Purpose and product definition

This document defines a desktop-browser-first Japanese practice application, optimized for laptop and desktop computers with microphones and speakers or headsets. A hosted modular ASR → conversation LLM → TTS pipeline delivers spoken replies; a separate hosted analysis model evaluates the learner’s versioned transcript asynchronously. After each turn, learners can inspect annotations and contextual feedback; at session end, they receive evidence-linked recurring patterns and practice recommendations. A licensed Japanese dictionary provides deterministic lexical data independent of LLM prose. The Japanese analyzer explicitly checks whether English-derived expressions are established and appropriate in the current conversational context.


## 1.1 Goals

- Make spoken Japanese practice accessible without scheduling a human partner.
- Optimize the primary experience for a desktop or laptop browser with keyboard/mouse navigation, headset controls, and a side-by-side transcript and analysis layout.
- Evaluate English-derived Japanese loanwords and English-to-Japanese lexical transfers for actual meaning, usage, register, and contextual appropriateness without overcorrecting normal Japanese.
- Distinguish what was spoken (audio), what speech-to-text recognized, what the learner confirms, and what the tutor recommends.
- Provide corrections that distinguish errors, acceptable alternatives, register issues, and uncertain interpretations.
- Make Japanese text explorable through furigana, word segmentation, readings, definitions, and grammar annotations.
- Aggregate verified observations across a conversation into actionable next practice.
- Keep real-time Japanese conversation responsive by running deeper reply and session analysis independently.
- Deploy initially with hosted inference APIs and retain the ability to change models/providers without modifying UI or learner data.


## 1.2 Out of scope

- No acoustic pronunciation quality scoring, pitch-accent detection, mora-duration analysis, phoneme alignment, or claims that a sound was pronounced correctly/incorrectly.
- No comprehensive JLPT course, human tutoring marketplace, animated tutor avatar, or native iOS/Android app for the initial release.
- Mobile browser layout and smartphone-specific audio optimization are optional follow-on improvements, not MVP acceptance requirements.
- No automatic high-stakes proficiency certification or unsupported numerical “fluency percentage.”
- No requirement for a custom-trained speech, translation, or language model in MVP.
- No on-device general-purpose LLM inference, dedicated production GPU server, or fully native speech-to-speech model in the initial release. *(MVP demo amendment, [ADR 003](adr/003-local-conversation-llm-for-mvp-demo.md): the conversation model may run locally on the developer's GPU behind an OpenAI-compatible adapter; nothing runs in the browser.)*


## 1.3 Terms and priorities

| Term | Meaning |
| --- | --- |
| Turn / reply | One learner utterance or one AI response, linked in chronological order. |
| Transcript revision | Versioned text of a learner turn: raw ASR plus optional learner-confirmed correction. |
| Observation | Feedback claim about grammar, naturalness, loanword appropriateness, context, or comprehension with provenance. |
| English-derived expression | A lexical borrowing or direct English influence (including katakana loanwords, wasei-eigo, and possible false friends); not automatically incorrect. |
| Conversation path | Latency-sensitive hosted ASR → fast conversation LLM → hosted TTS workflow. |
| Analysis path | Asynchronous hosted LLM evaluation of a transcript revision, verification, and aggregation. |
| P0 | Required for MVP release (except items marked *Deferred (ADR 002)*). |
| P1 | First follow-on iteration. |
| P2 | Later improvement; not an MVP dependency. |


# 2. Users, scenarios, and primary journeys

Primary learner: Japanese students with enough vocabulary for short conversations (roughly beginner-intermediate through intermediate); their reading and speaking abilities may differ. User-selected proficiency is only an initial preference, not an objective placement score.


## 2.1 Core scenarios

| Scenario | Typical goal | Configured register |
| --- | --- | --- |
| Free conversation | Chat about daily activities or interests | Casual or polite |
| Restaurant roleplay | Order, ask questions, pay | Polite |
| Travel interaction | Ask for directions or explain plans | Polite |
| Work / school exchange | Explain tasks and ask clarifying questions | Polite / formal |
| Tell a story *(added, ADR 036)* | Tell a story; the partner listens and asks what happened | Casual or polite |


## 2.2 End-to-end user flow

1. Learner opens the app (no sign-in in the MVP demo; ADR 002) and selects difficulty, Japanese display preferences, and a conversation scenario.
2. Learner starts a voice session in a desktop browser; the computer microphone captures audio and the hosted ASR → fast LLM → TTS path produces Japanese text and synthesized speech.
3. ASR stores a provisional transcript for each learner reply; the learner may correct it at any time. Background analysis starts without delaying the spoken AI response.
4. Reply Analysis displays editable transcript, furigana, clickable vocabulary, grammar/naturalness/register and loanword-usage assessment, and suggested alternatives.
5. Learner challenges questionable feedback or saves relevant vocabulary and expressions.
6. At session end, an asynchronous job produces Conversation Analysis from the latest valid, revision-matched reply findings.
7. Learner opens linked replies, reviews vocabulary/grammar, and optionally starts targeted practice.


# 3. Information architecture and interface

Primary navigation follows the proposed four-tab mockup: Conversation Analysis, Reply Analysis, Vocabulary, Grammar. The current session remains visible in a shared header. The desktop view should use the available horizontal space for side-by-side conversation and feedback panels. “Reply Analysis” operates on a selected learner reply; Vocabulary and Grammar support both entire-session and selected-reply scopes.

| Area | Required content | Key interaction |
| --- | --- | --- |
| Conversation Analysis | Summary; supported behavioral observations; recurring error patterns; strengths; top three priorities | Click a finding to open its cited learner replies |
| Reply Analysis | Audio replay, editable ASR, annotated Japanese, grammar/naturalness/register/loanword findings, suggested phrasing | Select reply; edit/confirm transcript; inspect spans; dispute feedback |
| Vocabulary | Words encountered, readings, definitions, part of speech, saved/review state | Search and save words; filter session vs reply |
| Grammar | Patterns encountered and applied, verified mistakes, contextual examples | Inspect grammar pattern; navigate to examples |


## 3.1 Reply analysis layout

```text
Session: Ordering at a restaurant      Selected learner reply: 5 / 18

AUDIO + TRANSCRIPT
  [Play / pause]  Original ASR [Edit]  [Confirm]  [Undo]
  Japanese transcript with optional ruby and selectable spans

ASSESSMENT
  Grammar: Correct / Correction suggested / Uncertain
  Naturalness: Natural / Alternative available / Uncertain
  Register: Appropriate / Context mismatch / Uncertain
  Loanword usage: Appropriate / Context-limited / Mismatch / Uncertain

SUGGESTIONS
  Verified issue and rationale  ->  proposed alternative
  [Listen to example] [Save] [Why?] [Dispute]
```


## 3.2 Conversation analysis layout

```text
CONVERSATION SUMMARY + SESSION FACTS
  Topics, scenario, duration, learner turn count

CONVERSATIONAL ABILITY
  Relevance, elaboration, initiative, register consistency
  (evidence-linked descriptions; no unsupported numeric scores)

RECURRING PATTERNS
  Pattern name  |  verified occurrence count  |  [View replies]

NEXT STEPS
  Up to three practice suggestions with source evidence
```


## 3.3 Desktop-browser interaction requirements

- Primary supported viewport: laptop/desktop browsers at 1280 × 720 and larger; use responsive resizing down to narrower desktop windows, with vertical scrolling instead of clipping.
- Provide a two-column session workspace when width permits: conversation/reply navigation on one side and selected analysis/dictionary details on the other; retain the four top-level tabs.
- All audio capture, playback, transcript editing, word selection, and feedback dispute actions must work by mouse and keyboard; focus indicators and accessible labels are required.
- Show microphone selection or the browser/system default microphone; clearly display permission and capture states, and permit manual record/stop/submit on browsers without reliable end-of-turn detection.
- Support current stable desktop Chrome, Firefox, and Edge; Safari support should be tested where available. Mobile optimization is deferred.


# 4. Functional requirements


## 4.1 Account, setup, and sessions

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-001 P0 — *Deferred (ADR 002)* | Learners can create a persistent account and securely sign in/out. MVP demo: a single implicit demo user; no sign-in. | When re-enabled: a user cannot read another user’s sessions by changing a URL. |
| FR-002 P0 | Learner profile stores preferred explanation language, script/furigana settings, and approximate skill level. | Preferences persist and apply to newly opened sessions. |
| FR-003 P0 | User selects free chat or one of at least three roleplay scenarios and a target register. | New session metadata records the selected scenario/register. |
| FR-004 P0 | User can start, pause, resume, and end a conversation; turn ordering is retained. | Pausing stops microphone capture; ended sessions remain readable. |
| FR-005 P1 | Session history can be searched by date, scenario, and topic. | Learner can reopen an earlier session and its feedback. |
| FR-007 P1 — *Added (ADR 009)* | A restaurant role-play has a setting the partner keeps consistent: a shop and a menu with prices picked from curated templates, the order as it changes, the bill and the stage of the visit. The learner sees it as a scene card. | The partner quotes menu prices; the bill equals the sum of the recorded order; items not on the menu cannot be recorded. |
| FR-009 P1 — *Added (ADR 011)* | When starting a session the learner can ask for objectives: two to four short goals for this conversation (e.g. "Order the 味噌ラーメン.", "Ask for the check."), written for the scenario, level and, in a restaurant, the shop's menu. They are shown as a checklist and ticked off when the learner reaches them; the summary shows which were reached. The AI partner is not told them. The session never waits for them: if they cannot be written, standard objectives are used. | Off by default; with it on, objectives appear within seconds; an objective is ticked only after the learner's own words reach it, not when the partner does it; template objectives are labelled as such. |
| FR-008 P1 — *Added (ADR 009)* | When the conversation has naturally finished, the partner offers to end the session ("End session" / "Keep talking"); listening pauses until the learner chooses. The session never ends without the learner's choice. | After paying and saying goodbye the offer appears; mid-order it does not; "Keep talking" resumes listening. |
| FR-019 P1 — *Added (ADR 014)* | Now and then something happens in the scene: the partner's character does something, or there is an outside event (rain, a phone, another customer). It appears as one line of Japanese text in the transcript, not spoken, and the partner knows about it. The learner's own actions, words and feelings are never narrated. | No line before the third AI reply or within three replies of the last one; none appears out of order after the learner has spoken again; reacting to one is not marked as ignoring the partner. |
| FR-019a P1 — *Added (ADR 017)* | The learner may describe the situation, the partner, the partner's name and whether the two know each other before a session. | The partner plays it from the first reply, feedback judges replies in that situation, and leaving it empty changes nothing. |
| FR-019b P1 — *Added (ADR 018)* | The learner chooses before each session whether they or the partner speak first. | With the partner first, their line is shown and spoken without the learner sending anything; if it fails the learner can still begin. |
| FR-019c P1 — *Added (ADR 019)* | Before the conversation begins, a voice is matched to the partner; the learner can listen, change it and begin. | The partner speaks every reply in the confirmed voice; if matching fails a voice is still proposed. |
| FR-019d P1 — *Added (ADR 022)* | During a conversation the sidebar shows where the learner and the partner are; the scene manager updates it when they move. | Arriving somewhere changes the setting; planning a trip does not; on a phone call each has their own place; the partner knows where they are. |
| FR-019e P1 — *Added (ADR 023)* | When the talk turns to going somewhere together now, the learner is asked whether to go. | "Go there" changes the setting and the partner knows; "Stay here" changes nothing; a trip for another day is not offered; nobody moves on an agreement alone. |
| FR-019f P1 — *Added (ADR 024)* | Now and then a line shows what the partner does while speaking, taken from what they say. | The action fits the line; it never describes the learner; nothing is shown when the two are not in the same place. |
| FR-019g P1 — *Added (ADR 025)* | Beginners can switch narrated scene lines to English. | The switch is shown in beginner sessions with a narrated line; lines without English stay in Japanese. |
| FR-019h P1 — *Added (ADR 026)* | The learner may give their name and background before a session. | A partner who knows them uses it; a stranger learns it only from what the learner says; the form remembers it. |
| FR-019i P2 — *Added (ADR 027), experimental* | The learner may bring a friend: a second character joins the conversation. | Off by default; each line is labelled with its speaker and spoken in their voice. |
| FR-019j P1 — *Added (ADR 029)* | Typed slash commands change the scene (/scene) and help the learner (/suggest, /say, /english, /replay, /end, /help). | Commands never reach the partner or the analysis; a refused direction says why. |
| FR-019l P2 — *Added (ADR 034)* | The learner says what they do (/do) and the system says how it turns out; chance (coins, dice, odds) is drawn fairly by the server, not chosen by the model. | Luck outcomes follow the server's draw; impossible actions are refused with a reason. |
| FR-019q P2 — *Added (ADR 041)* | The partner remembers what was said earlier in a long conversation, and a partner who knows the learner remembers what the learner told them in earlier conversations. | Memories follow transcript corrections and session deletion; strangers are never told; a failed recall never fails a reply. |
| FR-019p P2 — *Added (ADR 039)* | What the learner does has consequences: the partner may act on it at once (in proportion, only if noticed), and what it sets in motion (such as the police coming) happens in later events. | Consequences follow the outcome actually shown; nothing happens over what nobody noticed. |
| FR-019o P2 — *Added (ADR 038)* | The learner may choose, in their preferences, a partner that thinks before each reply: slower, perhaps better replies. Offered only where the model server supports it. | The choice applies from the next reply; with it off, replies are as fast as before. |
| FR-019n P2 — *Added (ADR 037)* | The learner can nudge the partner (/poke) to do something that suits the moment, first anything the partner said they would do; the partner may then say something with it. | The action fits the place and talk and is shown as the partner's; luck in it is drawn fairly; nothing is shown if no fitting action is found. |
| FR-019m P2 — *Added (ADR 036)* | Storytelling practice: the learner tells a story on their own topic or a random idea; the partner listens; afterwards the story is told again naturally, with tips. | The partner never takes over the story; tips quote only words the learner said; an edited story's review is shown as out of date. |
| FR-019k P2 — *Added (ADR 030)* | The robot avatar shows how the partner feels after each reply. | Judged after the reply, never delaying it; a guess from the words, not shown as a measurement. |
| FR-006 P1 — *Added (ADR 007)* | At session start the learner can choose a speaking style for the AI partner (standard, Kansai-ben, Tsugaru-ben, business, close friend), each spoken by a configured LoRA adapter, except business (ADR 020) and close friend (ADR 021), which use the prompt alone. Styles without an adapter are listed but disabled. The reply analyzer treats forms that fit the chosen style as correct. | Session records the style; replies name the adapter model; an unavailable style cannot be chosen; Kansai forms are not reported as errors in a Kansai session. |


## 4.2 Audio conversation (no pronunciation scoring)

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-010 P0 | Capture user microphone audio with explicit browser permission, recording state, and accessible controls. | Denied permission gives a usable recovery path; no silent recording. |
| FR-011 P0 | Use a hosted Japanese-capable ASR service to produce a provisional transcript; retain original audio while replay is enabled. | Replay and ASR text are associated with the correct learner turn. |
| FR-012 P0 | Generate contextual replies with a fast hosted conversation LLM and a hosted Japanese TTS service; preserve response text. | AI response text equals or faithfully corresponds to spoken output. |
| FR-013 P0 | Server-side conversation orchestrator maintains scenario, prior context, learner difficulty, register, and conversation model configuration. | Five-turn scripted test remains in chosen scenario unless user changes it. |
| FR-014 P0 | Provide clear listening/transcription/generation/speaking/failure states; allow retry, and never block the spoken response on grammar analysis. | Failed turn can be retried without losing prior conversation. |
| FR-015 P1 | Allow optional text-only turns and on-demand English clarification. | Learner may type a turn without enabling microphone. *(ADR 028: any finished AI reply can be translated into English on request.)* |
| FR-016 P1 | Support optional slower TTS playback without interpreting modified audio as a learner pronunciation score. | Playback speed alters listening only; assessment remains transcript-based. |
| FR-017 P0 | Provide desktop-browser recording and playback controls for keyboard, mouse, and common headset use; microphone permission and selection states are visible. | A learner can record, submit, replay, and navigate without a touch screen. |
| FR-018 P0 — *Amended (ADR 015)* | Render a usable desktop session workspace with side-by-side transcript/conversation and analysis panels at standard laptop widths. While talking, the analysis panel opens on request; an ended session opens with both. | At 1280 × 720 and 1440 × 900, no critical control is clipped or overlapped. |


## 4.3 Transcript accuracy and revision control

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-020 P0 | For every learner reply, show the untouched original ASR transcript and an editable learner-confirmed text field. | Both original and current text can be retrieved after editing. |
| FR-021 P0 | Distinguish “I said this” transcript edits from grammatical improvement suggestions. | An ASR correction is not counted as a learner grammar mistake. |
| FR-022 P0 | Allow edit, confirm, and revert operations; track revision number, timestamp, and actor. | Reversion restores a prior transcript without changing audio. |
| FR-023 P0 | Analyses reference an exact transcript revision; edits mark previous findings stale and queue reanalysis. | Stale feedback is not shown as current after transcript changes. |
| FR-024 P0 | Conversation-wide totals and pattern references refresh after turn analysis changes. | Correcting an ASR mistake removes any resulting false pattern count. |
| FR-025 P1 | Display ASR ambiguity when available, without implying provider confidence is calibrated. | Uncertain text is indicated with an explanation or omitted if unavailable. |


## 4.4 Reply Analysis

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-030 P0 | User can move between learner replies using a chronological selector and previous/next controls. | Selected reply and context remain synchronized. |
| FR-031 P0 | Display Japanese with toggleable furigana and clickable word-level spans. | Click on 映画 opens entry including えいが and its definitions. |
| FR-032 P0 | Show distinct assessments for grammar, naturalness, and register appropriateness. | Correct grammar can coexist with a naturalness suggestion. |
| FR-033 P0 | Feedback labels include correct, supported correction, suggestion, and uncertain; unsupported claims can be withheld. | A verified acceptable variant is not labeled an error. |
| FR-034 P0 | Each identified issue has source span, category, short rationale, proposed revision, and evidence/context. | Selecting an annotation highlights its linked feedback. |
| FR-035 P0 | Allow playback of the original learner reply and AI example pronunciation via TTS. | Playback does not present acoustic scoring. |
| FR-036 P1 | User can dispute a feedback item; system tracks dispute and independently re-evaluates without silently rewriting history. | Both original finding and disposition remain auditable. |
| FR-037 P1 | Allow save of useful expressions and grammar examples to a personal review collection. | Saved item preserves sentence, source reply, and content revision. |
| FR-038 P1 | Provide contextual “explain why” expansions while limiting unsolicited feedback to the most actionable items. | Every explanation is attached to a specific turn/span. |
| FR-03A P0 | Assess whether each reply responds to what the AI partner just asked or offered (ADR 008). An ignored direct question is shown as a failed exchange, citing the partner's question, with a reply that answers it. | A reply that ignores 「辛さはどうしますか？」 is flagged; 普通で。 and a polite refusal are not. |
| FR-039 P0 | Show an explicit contextual loanword-usage assessment when the analyzer detects potentially English-derived vocabulary; differentiate established Japanese use from suggestions or mismatches. | Selecting the highlighted item shows an explanation tied to meaning, register, and the scenario, not a blanket katakana warning. |


## 4.5 Conversation Analysis

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-040 P0 | Produce concise summary of subject matter and observed communication effectiveness. | Summary does not invent actions or topics absent from transcript. |
| FR-041 P0 | Display factual session metadata: duration, learner turns, scenario, and topics. | Counts and duration match stored events. |
| FR-042 P0 | Aggregate verified mistakes and observations by grammar category across learner replies. | Every count is traceable to exactly listed turn IDs. |
| FR-043 P0 | Display strengths and a maximum of three prioritized practice areas with supporting examples. | Recommendation links open cited reply analysis. |
| FR-044 P1 | Assess contextual conversational behaviors: relevance, elaboration, initiative, coherence, register consistency. | Explanations refer to observable turns and scenario demands. |
| FR-045 P1 | Refresh conversation summary after changed/withdrawn reply findings; display last analysis timestamp. | Summary does not retain invalidated errors. |
| FR-046 P1 | Offer targeted follow-up session seeded by top improvement area. | Follow-up uses chosen target while remaining conversational. |


## 4.6 Vocabulary and grammar

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-050 P0 | Vocabulary view lists words found in a conversation with surface form, lemma, kana, gloss, and POS. | Known word lookup returns a source-backed sense. |
| FR-051 P0 | Selecting a transcript token opens dictionary senses and alternative readings; disambiguate using context when possible. | Ambiguous はし does not show one unjustified meaning as certain. |
| FR-052 P0 | Allow user to search by Japanese script, kana, or English query. | Lookup returns relevant matching dictionary entries. |
| FR-053 P1 | Save/review vocabulary with source sentence, selected sense, and per-user review status. | The saved sense remains stable across later context changes. Implemented 2026-12-11 (ADR 032): lists, words to practise after a session, FSRS flashcards. |
| FR-054 P1 | Display word occurrences and allow session vs reply filtering. | Changing scope updates only scoped terms. |
| FR-060 P0 | Identify salient grammar constructions in the confirmed reply text and display explanations. | A known pattern such as ～ました is linked to its span. |
| FR-061 P0 | Grammar tab groups correctly used patterns, improvement candidates, and evidence-linked examples. | Each shown claim points to at least one existing reply. |
| FR-062 P1 | Maintain a small curated grammar concept catalog independent of dictionary entries. | A grammar item resolves to an explanation and examples. Implemented 2026-12-11 (ADR 033): 33-point catalogue. |
| FR-063 P1 | Allow save/review of grammar examples and targeted practice initiation. | Saved item contains exact source context and pattern ID. Implemented 2026-12-11 (ADR 033): grammar lists and model-checked drills. |


### 4.6.1 English-derived vocabulary and cognate analysis

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-064 P0 | The Japanese analyzer must inspect confirmed utterances for possible English-derived vocabulary, direct English insertions, wasei-eigo, and false-friend/meaning-shift risks. | A suite containing common Japanese borrowings and misleading English lookalikes produces distinct findings. |
| FR-065 P0 | For each candidate, evaluate whether the expression is actually used in Japanese with the intended sense, register, collocation, and scenario; never treat katakana or English origin alone as an error. | Natural uses of アプリ and コンビニ are accepted; context-dependent uses receive nuanced assessments. |
| FR-066 P0 | Emit status as appropriate, context-limited suggestion, meaning mismatch, or uncertain; if a problem is supported, propose a natural Japanese alternative with a concise explanation. | An unsupported “this word is not Japanese” claim is withheld; acceptable variants are not marked incorrect. |
| FR-067 P0 | Consult JMdict meanings and readings when available and attach entry/sense provenance; dictionary absence or incomplete usage labels alone must not prove incorrectness. | A known loanword entry is linked; an unknown term returns uncertain rather than an invented dictionary judgment. |
| FR-068 P1 | Aggregate repeated verified loanword misuse separately from grammar mistakes in Conversation Analysis and allow navigation to affected replies. | A confirmed recurring meaning-shift issue links only to current-revision affected turns. |
| FR-069 P1 | Allow learners to request an expanded explanation comparing the Japanese word with its English lookalike, including typical contexts and examples. | Expanded note explicitly states if the two words have different senses or usage restrictions. |


## 4.7 Dictionary integration

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-070 P0 | Use an existing licensed Japanese lexical resource: JMdict (English glosses) as the source of dictionary truth. | The system can run dictionary lookup without querying an LLM. |
| FR-071 P0 | Implement DictionaryProvider adapter with lookup, search, and get_entry methods independent of storage engine. | Tests can swap a mock provider for the packaged dictionary. |
| FR-072 P0 | MVP provider uses local JMdict-derived SQLite accessed via Jamdict, or equivalent versioned importer. | Japanese and English queries work when no external dictionary website is accessible. |
| FR-073 P0 | Morphological tokenizer identifies word spans, base forms, readings, and part of speech for dictionary matching. | Inflected 食べました can resolve to base verb 食べる. |
| FR-074 P0 | Dictionary results preserve sense ordering, writing/reading alternatives, POS, provenance, and entry ID. | Polysemous entries show multiple senses rather than a fabricated single definition. |
| FR-075 P0 | Token/ruby annotations carry revision-safe text offsets and are invalidated after transcript edit. | Highlights never point into an outdated transcript revision. |
| FR-076 P0 | Display dictionary attribution, dataset version, and licensing notice in app Sources/About. | User can access official EDRDG attribution and license link. |
| FR-077 P1 | Support version-pinned dataset refresh with index rebuild, smoke tests, and rollback. | Failed import leaves previous dictionary version usable. |
| FR-078 P1 | Optionally augment word-specific ruby rendering with JmdictFurigana; do not assume it parses sentences. | Kana readings align with selected JMdict writing/reading pair. |
| FR-079 P1 | Permit users to select another dictionary sense or correct token segmentation when automatic choice is wrong. | Selected interpretation persists for the reply without rewriting the source dictionary. |
| FR-080 P0 | Expose dictionary entry and sense IDs to lexical-appropriateness analysis; distinguish dictionary facts from model judgments about conversational frequency or register. | Analysis evidence records which claims come from JMdict and which are contextual inferences. |


## 4.8 Learning history, quality, and privacy

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-090 P1 | Persist per-user observations by concept, date, context, and verified outcome; avoid uncalibrated mastery percentages. | Learning history shows supporting sessions and evidence. |
| FR-091 P1 | Allow user to mark feedback useful/incorrect and collect aggregate quality measures. | Feedback votes link to immutable analysis IDs. |
| FR-100 P0 | User can delete a session and all associated audio, transcript, annotations, and saved copies subject to documented backups. | Deleted data is inaccessible and queued for backup expiry. |
| FR-101 P0 | Obtain explicit consent for microphone access and inform users of external AI/audio processors. | Notice appears before first transmission to external provider. |
| FR-102 P0 | Let users export their transcripts and analysis in JSON. | Export includes turns, revisions, and source-linked feedback. |
| FR-103 P1 | Provide audio retention settings; proposed default 30 days, configurable by deployment. | Expired audio is unavailable for playback and storage cleanup is verified. |
| FR-104 P1 | Provide controls for speech synthesis voice and transcript display assistance. | Settings persist across sessions. |


## 4.9 Hosted inference and orchestration

| ID / priority | Requirement | Verification |
| --- | --- | --- |
| FR-110 P0 | Route live conversation to a configurable hosted, low-latency Japanese LLM; route reply/session feedback to a separately configurable, stronger hosted analysis LLM. | Changing analysis_model does not alter the conversation_model setting or conversation latency. |
| FR-111 P0 | Implement interchangeable provider interfaces for ASR, conversation LLM, analysis LLM, and TTS; model/provider IDs are configuration, not client code. | A mock or alternate provider can replace each component in an integration test. |
| FR-112 P0 | Process voice turns as record/upload → ASR → conversation model → TTS; return displayed reply text and generated audio. | A Japanese test utterance produces a transcript, coherent text, and matching playable Japanese audio. |
| FR-113 P0 | Queue analysis independently after a transcript is available; analysis failures must not prevent the conversational reply or lose a turn. | Simulated analysis timeout still allows the user to hear the response and continue. |
| FR-114 P0 | Persist raw ASR, user transcript revisions, AI reply text, analyses, and source model/prompt versions separately. | Changes to the corrected transcript invalidate only dependent findings, not the original recording or AI reply. |
| FR-115 P0 | Send provider credentials only from trusted backend code; enforce owner-scoped API access (MVP demo: one demo owner, ADR 002) and prevent leaked keys in browser assets. | Static client bundle and network capture contain no long-lived inference keys. |
| FR-116 P0 | Record per-stage time, model identifiers, input/output usage when available, provider error codes, and estimated cost per turn. | A test session can be attributed to ASR, LLM, TTS, and analysis usage without recording API secrets. |
| FR-117 P1 | Where supported, stream text/TTS chunks at safe Japanese phrase boundaries to lower time-to-first-audio. | Audio begins before complete synthesis while the final text and audio stay consistent. |
| FR-118 P1 | Allow audio transport to evolve to WebSocket/WebRTC or native speech-to-speech behind a voice-session adapter, while keeping analysis and transcript APIs stable. | A substitute voice transport passes existing transcript, storage, and analysis contract tests. |
| FR-119 P1 | Add locally executed end-of-turn detection/voice activity detection in supported desktop browsers, with a manual submit fallback. | No end-of-turn ambiguity prevents the user from completing a recorded reply. |
| FR-120 P0 | Session analysis is built only from current, accepted reply findings and session context; it runs asynchronously after session end. | Ending a session returns promptly, and a corrected earlier reply causes session analysis refresh. |
| FR-121 P1 | Allow the learner to interrupt (barge in on) the AI's spoken reply; playback stops and only the part actually played counts as the AI's turn in the conversation; the rest of the generated text is kept but shown as not heard ([ADR 005](adr/005-prioritize-live-conversation.md), slice 3). | Speaking during AI playback stops it within a short delay; the AI's own voice does not trigger an interruption with common headsets. |


# 5. Dictionary and Japanese NLP specification


## 5.1 Recommended source and delivery

Recommended lexicon: JMdict maintained by the Electronic Dictionary Research and Development Group (EDRDG). Use the Japanese-English component. For MVP, use the Jamdict Python package plus its local SQLite-backed data bundle to reduce ingestion work; retain the option to ingest official JMdict XML or jmdict-simplified JSON into a versioned local database later. This is a dictionary interface, not a dependency on a third-party dictionary website.

SudachiPy is recommended for tokenization and lemma/reading extraction. These are separate responsibilities: Sudachi decides sentence segmentation and morphological forms; JMdict provides dictionary entries and senses. Context-sensitive sense selection is a ranked recommendation, not a guaranteed fact. JmdictFurigana can help align ruby within a chosen dictionary word, but explicitly does not perform full sentence segmentation.


## 5.2 Interface contract

```text
DictionaryProvider
  lookup(surface, lemma?, reading?, context?) -> DictionaryCandidate[]
  search(query, language, limit=20)        -> DictionaryCandidate[]
  get_entry(source_entry_id)              -> DictionaryEntry | null
  get_version()                            -> DictionaryProvenance
```

Every candidate should return: stable source entry ID, matching writing(s), reading(s), ordered gloss/sense list, POS and usage tags if available, match origin (surface/lemma/reading/English), and provenance. Context ranking should never hide legitimate alternate senses. Cache frequently used lookups and expose a “not found” result rather than invented dictionary definitions.


## 5.3 Example backend request and normalized response

```text
GET /api/v1/dictionary/lookup?surface=食べました&lemma=食べる

{
  "query": {"surface": "食べました", "lemma": "食べる"},
  "source": {"name": "JMdict", "dataset_version": "<pinned-build>"},
  "candidates": [{
    "entry_id": "<JMdict-entry-id>",
    "writing": "食べる",
    "reading": "たべる",
    "part_of_speech": ["verb"],
    "senses": [{"sense_index": 1, "glosses": ["to eat"]}],
    "match_type": "lemma"
  }]
}
```

The JSON above is an API contract example, not a claim about the exact output or identifiers of Jamdict. Backend adapters normalize provider-specific structures to this format. Store the dataset version alongside saved word senses to make future refreshes predictable.


## 5.4 Token annotation contract

Annotations must reference a specific transcript revision. Use offsets counted in Unicode code points in the original confirmed transcript, with a documented conversion to JavaScript string indices in the frontend. Treat punctuation and inflections explicitly. For each token, keep surface form, lemma, kana reading, POS, start/end offsets, token ID, and optional selected dictionary entry/sense. The frontend can use <ruby><rt> for reading display, with safe escaping.

Sample behavior: 食べました is segmented into the verb base and auxiliary forms as appropriate for the tokenizer, while the click target may group them into a learner-friendly lexical unit “食べる”. For はし, multiple readings/senses such as 橋, 箸, and 端 remain available; contextual ranking may suggest one without claiming absolute certainty.


## 5.5 Licenses and maintenance

JMdict is distributed under CC BY-SA 4.0 with EDRDG-specific attribution instructions. The product must credit the project in a visible Sources/About screen, include source/version and license links, and preserve applicable obligations for derivative dictionary data. Commercial distribution, cached extracts, user exports containing dictionary content, and bundled dictionary packages require license review before launch. The rights for additional translation languages may differ; MVP uses English glosses only.

For production releases, pin the dictionary version, record source checksum and import time, provide an update procedure, and perform regression tests before activating a refreshed build. Updates should not overwrite user-selected interpretations or break historical saved-word references.


# 6. Analysis pipeline and correctness policy

```text
DESKTOP BROWSER: mic + optional local VAD + playback
               |
               v
BACKEND: receive turn / persist audio
               |
               v
         Hosted Japanese ASR ---> immutable raw ASR + transcript revision
               |                                      |
               +-------------------+------------------+
                                   |                  |
                         LATENCY-SENSITIVE       ASYNCHRONOUS
                         CONVERSATION PATH       ANALYSIS PATH
                                   |                  |
                             fast hosted LLM     tokenize + JMdict
                                   |                  |
                             hosted TTS         stronger hosted LLM
                                   |                  |
                             text + audio       verify / abstain
                                   |                  |
                             DESKTOP playback     versioned feedback
                                                      |
                                                session aggregation
```


## 6.1 Evidence and display states

- Audio is evidence of what was recorded, but no acoustic pronunciation claims are made in this release.
- Raw ASR is a machine hypothesis. An edit is the learner’s assertion of what was said, not a correction of their language skill.
- A grammar correction must identify a defensible error in the confirmed text and preserve intended meaning.
- Naturalness and register suggestions must be labeled as suggestions when the original is acceptable.
- If uncertainty is high or the alternatives are context-dependent, explicitly abstain or ask for clarification.
- Do not display LLM-generated numerical confidence as calibrated probability without separate calibration work.
- The low-latency conversational reply must never wait for an analysis or verification response; analysis can display as pending.
- Store the revision, model, and prompt used for each feedback run, and discard superseded results from aggregate metrics.


## 6.2 Analysis item payload

```text
{
  "analysis_id": "uuid", "turn_id": "uuid", "transcript_revision": 3,
  "category": "grammar | naturalness | register | loanword_usage | responsiveness | comprehension",
  "disposition": "correct | correction | suggestion | uncertain",
  "span": {"start_cp": 4, "end_cp": 7},
  "source_text": "...", "suggested_text": "...",
  "explanation": "...", "verification_state": "accepted | abstained | disputed",
  "lexical_assessment": {
    "kind": "established_loanword | wasei_eigo | false_friend | code_switch | other",
    "usage_status": "appropriate | context_limited | meaning_mismatch | uncertain",
    "dictionary_entry_ids": [], "intended_sense": null
  },
  "model_version": "...", "created_at": "..."
}
```

Only feedback with a valid current revision and an accepted verification state is eligible for verified session error counts. “Comprehension” and “initiative” are session-context observations, not direct proofs of underlying language competence.


## 6.3 Mandatory Japanese analyzer policy: loanwords and English influence

Treat “English cognate” broadly as an English-derived or English-looking expression the learner uses in Japanese. This includes established katakana loanwords (外来語), Japanese-coined English-style expressions (和製英語), English words inserted directly, and false friends where Japanese and English meanings diverge. Some katakana words are perfectly ordinary Japanese; the objective is appropriateness, not eliminating borrowings.

The following instruction is a required part of the structured reply-analysis prompt (or equivalent independently tested rule), for every confirmed learner utterance:

```text
MANDATORY LOANWORD / ENGLISH-INFLUENCE CHECK
1. Identify any likely English-derived expression, direct English word, or English-like coinage.
2. Determine whether native Japanese speakers use this expression, and in what sense, register, and collocations.
3. Evaluate the ACTUAL utterance against its topic, audience, and intended meaning; do not infer an English intention without contextual evidence.
4. Classify each candidate: appropriate / context-limited suggestion / meaning mismatch / uncertain.
5. If inappropriate, explain the specific mismatch and suggest a natural Japanese expression without changing the intended message.
6. Do not penalize katakana or cognate origin by itself, invent dictionary attestations, or make claims of rarity without evidence.
7. Cross-check dictionary senses where available. JMdict absence is not evidence that a word is invalid; abstain when uncertain.
8. A correct, natural borrowed term needs no negative feedback.
9. Evaluate the CURRENT confirmed transcript revision; update and re-verify after edits.
```

Illustrative policies: アプリ (“app”) in ordinary daily conversation is appropriate; コンビニ (“convenience store”) is normal conversational Japanese. マンション often refers to an apartment/condominium building in Japanese rather than an English-style mansion, but the sentence マンションに住んでいます is natural and must not be called wrong without evidence of a mismatched intended meaning. エビデンス may fit business or professional jargon, while 証拠 often fits an everyday evidentiary context better; treat this as register/context guidance unless a real semantic error is demonstrated.

For each flagged item, return source span, original form, proposed alternative (if warranted), meaning/context rationale, status, confidence tier/uncertainty, and provenance to dictionary entry and sense IDs where available. Show “loanword usage” as its own assessment in Reply Analysis; include repeated *verified* issues in Conversation Analysis without combining them with grammatical error totals. Do not assign calibrated probability values based solely on an LLM self-rating.


# 7. Data model

| Entity | Core fields / relationships |
| --- | --- |
| users / profiles | user_id; preferences; account identity (nullable for the MVP demo user, ADR 002); created_at |
| sessions | session_id; user_id; scenario_id; register; status; started_at; ended_at |
| turns | turn_id; session_id; speaker; order_index; audio_object_key; original_asr; current_revision |
| transcript_revisions | turn_id; revision_no; text; editor; created_at; confirmed_at |
| analysis_runs | analysis_id; turn_id or session_id; transcript_revision; provider/model/prompt versions; job/status |
| model_configurations | environment; role (conversation/analysis); provider; model ID; parameters; active version |
| provider_usage_events | turn/session ID; pipeline stage; request ID; duration; tokens/audio units; estimated cost; status |
| annotations | analysis_id; token/span offsets; category; dictionary_entry_id; attributes |
| feedback_items | analysis_id; category; disposition; explanation; proposed_text; verification_state |
| lexical_assessments | feedback_id; token/span; kind; usage_status; intended sense; alternative; JMdict entry/sense IDs; contextual evidence |
| dictionary_links | turn_id; revision_no; token_id; JMdict entry_id; selected sense; dataset_version |
| saved_vocabulary | user_id; entry_id; sense; source turn; review state; saved_at |
| grammar_concepts / observations | concept_id; explanation; user evidence links; verification outcomes |
| feedback_disputes | feedback_id; user_id; reason; recheck decision; timestamp |

Every session and turn is owner-scoped (in the MVP demo all data belongs to the single demo user; ADR 002). Audio objects belong to turns and carry deletion/expiration metadata. Analyses are immutable records; a new analysis supersedes an older one. Prohibit cascading reuse of stale annotation offsets after an edit. Record provider request identifiers without storing sensitive request payloads in routine telemetry; retry workers idempotently and prevent late, obsolete model results from overwriting current feedback.


# 8. External services and suggested stack

| Layer | Initial choice | Notes |
| --- | --- | --- |
| Desktop web frontend | Next.js + React + TypeScript | Desktop browser mic/headset capture, playback, keyboard controls, side-by-side analysis; no local general LLM |
| Backend / orchestrator | FastAPI (Python) | Server-side session manager and provider routing; no client API keys |
| Application database | PostgreSQL | Profiles, sessions, transcripts, results, study state |
| Dictionary data | JMdict through Jamdict + SQLite | Read-only local lexicon; separate from mutable user data |
| Japanese NLP | SudachiPy + sudachidict_core | Morphological analysis; version-pin compatible package versions |
| Speech recognition | Hosted Japanese-capable ASR via adapter | Separate original audio, raw ASR, learner-confirmed revisions |
| Conversation LLM | Hosted low-latency model via ConversationModel adapter | Natural Japanese; configurable separately from analysis model |
| Analysis LLM | Hosted higher-capability model via AnalysisModel adapter | Structured feedback; independent verification, abstention, session summary |
| Voice synthesis | Hosted Japanese TTS via adapter | Start with full-turn playback; optionally stream safe phrase chunks |
| Audio storage | Private S3-compatible object store / encrypted local volume | Signed temporary access; retention, purge, backup controls |
| Background jobs | Worker process; queue/Redis if needed | Nonblocking reply/session analysis, idempotent retry and revision checks |
| Initial deployment | Docker Compose + Caddy on CPU VPS | Next.js, FastAPI, PostgreSQL, worker; external inference APIs |


## 8.1 Deployment decision and boundaries

MVP deployment choice: a cloud-hosted, modular application with external inference APIs. A desktop or laptop browser is the primary target client, not an inference host; smartphone support is a possible later enhancement. Do not require an on-device 2–4B model, customer-installed model weights, a production GPU, Kubernetes, or independently deployed microservices. Run Next.js, one FastAPI backend, PostgreSQL, and one background worker on a small CPU host using Docker Compose and Caddy; move to managed platforms if needed. External model/provider selections are configuration, subject to Japanese quality, latency, privacy, regional availability, and cost validation.

| Execution boundary | Runs here | Avoid here |
| --- | --- | --- |
| Desktop browser | Mic permission, capture, optional VAD, playback, UI and Japanese ruby rendering | Provider secrets, authoritative grammar scoring, GPU inference |
| App backend (CPU) | Sessions, auth (deferred in the MVP demo, ADR 002), model routing, ASR/LLM/TTS calls, tokenization, dictionary access | Blocking on detailed feedback before replying |
| Background worker | Reply analysis, verification, session aggregation, reanalysis after edits | Client-visible synchronous dependencies for conversation |
| Inference providers | Japanese ASR, fast conversational LLM, stronger analytic LLM, Japanese TTS | Canonical transcript storage or source-of-truth study records |


## 8.2 Model and voice adapter contracts

```text
SpeechRecognizer.transcribe(audio, language="ja") -> AsrResult
ConversationModel.stream_reply(session_context, transcript) -> TextChunks
AnalysisModel.analyze_reply(context, transcript_revision) -> StructuredFeedback
AnalysisModel.analyze_session(revision_matched_findings) -> SessionSummary
SpeechSynthesizer.speak(japanese_text, voice, streaming?) -> AudioChunks
VoiceSessionTransport.submit_turn(audio) -> TurnEvents
```

Each adapter records provider/model identifiers and relevant versions. The fast conversation model and stronger feedback model must be independently configurable, and each must have Japanese-specific regression tests. A different provider may be used for feedback verification. The initial voice transport is recorded-turn HTTP with optional streamed return; WebSocket/WebRTC or speech-to-speech are later options behind the transport boundary, never requirements for the MVP.


## 8.3 Request lifecycle and concurrent analysis

1. Capture the utterance in the desktop browser and submit the recording to the backend (authenticated once ADR 002 is reversed) with a stable client turn ID.
2. Persist audio under the user/session and call hosted Japanese ASR; create an immutable raw transcript and current revision.
3. Start the fast hosted conversation model immediately from the ASR transcript and server-side session context; synthesize and return Japanese audio and matching reply text.
4. Independently enqueue lexical/grammar analysis on the same versioned transcript, apply verification and uncertainty rules, and publish status as pending/completed/failed.
5. When the user corrects ASR, increment the transcript revision, enqueue new analysis, mark older results stale, and recompute dependent session findings.
6. At session end, enqueue a summary over current, evidence-linked findings; do not block session closure while it completes.


## 8.4 Deployment, security, and operations

- Authentication and authorization are enforced in the backend (MVP demo: no authentication, single demo user; deploy on localhost/private network or behind a shared gate; ADR 002); secrets are held server-side. If a later WebRTC provider requires direct browser access, the backend issues short-lived, narrowly scoped credentials.
- Use TLS, Caddy reverse proxy, HTTP upload size/time limits, rate limits, usage quotas, and strict per-user storage access controls.
- Track p50/p95 time-to-first-audio, ASR latency, conversation model latency, TTS latency, analysis queue duration, error rates, and estimated cost by stage and provider.
- Use durable turn IDs and idempotency keys for retries so a network failure cannot duplicate learner turns or corrupt transcript revisions.
- Treat user audio, Japanese transcripts, and feedback as private content; disclose external processors and implement deletion/retention policies.
- Benchmark provider changes against a Japanese test set containing valid variants, genuine errors, register differences, and ASR mistakes before rollout.


## 8.5 Minimal HTTP interface

| Endpoint | Purpose |
| --- | --- |
| POST /api/v1/sessions | Create session with scenario/register preferences |
| POST /api/v1/sessions/{id}/turns | Submit user audio or text; idempotency key; returns turn IDs and processing state |
| GET /api/v1/turns/{id}/events | Poll or stream turn stages: ASR, reply text, synthesized audio availability |
| PATCH /api/v1/turns/{id}/transcript | Confirm/edit transcript; trigger revision invalidation |
| GET /api/v1/turns/{id}/analysis | Retrieve latest revision-matched reply assessment |
| GET /api/v1/sessions/{id}/analysis | Retrieve current or pending session summary and evidence links |
| GET /api/v1/dictionary/lookup | Lookup by surface / lemma / reading |
| GET /api/v1/dictionary/search | Search Japanese or English terms |
| POST /api/v1/vocabulary/saved | Save a dictionary entry and selected sense |
| POST /api/v1/feedback/{id}/disputes | Flag a questionable correction |
| DELETE /api/v1/sessions/{id} | Request deletion of session and dependent data |

Request/response schemas must be defined in OpenAPI and validated server-side. Initial turn submission uses HTTPS HTTP with record/submit semantics; the event endpoint may be implemented using polling or server-sent events. Audio upload storage strategy (multipart versus pre-signed URL), streaming audio details, queue technology, and vendor/provider choice remain implementation decisions. Preserve adapter contracts for later WebSocket/WebRTC transport.


# 9. Nonfunctional requirements and quality gates

| ID | Target (proposed, to validate during MVP) | Test |
| --- | --- | --- |
| NFR-01 | Dictionary warm lookup p95 ≤ 300 ms on target host. | Benchmark 1,000 representative lookups. |
| NFR-02 | Voice end-of-turn → first audible AI audio: target median ≤ 2 s; initial release gate p95 ≤ 8 s under defined network and short-turn tests. | Time complete ASR → LLM → TTS path in target desktop browsers; log per-stage distributions. |
| NFR-03 | Reply analysis available p95 ≤ 30 s after confirmed transcript; session summary p95 ≤ 60 s after end. | Measure async job latency excluding sustained outage. |
| NFR-04 | Do not silently lose a turn or transcript edit during transient failures. | Fault injection for API/ASR/LLM retries. |
| NFR-05 | Read-only cross-user isolation (*deferred* in the MVP demo, ADR 002); TLS in transit when exposed beyond localhost; restricted audio URLs. | Authorization and storage permission tests (cross-user part deferred). |
| NFR-06 | Keyboard usable navigation, visible audio state, captions/transcript for audio, accessible contrast. | Automated accessibility scan + manual keyboard test. |
| NFR-07 | Track stage latency p50/p95, errors, estimated cost per turn/active voice minute, ASR edits, feedback disputes, and false corrections. | Session telemetry attributes calls to ASR, conversation model, TTS, and analysis. |
| NFR-08 | Correction precision ≥ 90% in an agreed, native-reviewed benchmark before broad beta; report coverage and recall alongside it. | Blind sample annotation with disagreement review. |
| NFR-09 | Conversation may continue if analysis fails or exceeds its normal latency target; no dependency on the analysis model for spoken reply. | Inject 30 s analysis outage; verify voice turn completes and feedback shows pending/error. |
| NFR-10 | Backend holds all long-lived inference keys; provider/model choice is configurable per role and can be swapped independently. | Inspect client bundle and replace analysis provider in a staged integration test. |
| NFR-11 | Estimate end-to-end cost per active speaking minute and per finished session before enabling unlimited paid usage. | Review usage and cost ledger across a representative multi-turn session. |
| NFR-12 | Desktop Chrome/Firefox/Edge at 1280 × 720 and 1440 × 900 support all P0 functionality with keyboard and mouse; no horizontal clipping of primary controls. | Browser matrix tests with microphone, playback, transcript edit, dictionary popover and analysis navigation. |
| NFR-13 | English-derived vocabulary feedback is reviewed separately for false corrections and failure to identify context-specific lexical mismatches. | Native-reviewed loanword test suite covering ordinary borrowings, wasei-eigo, false friends, register and ambiguous cases. |

These are release targets, not current measured performance. They should be revised after benchmarking the selected providers, deployment environment, and Japanese learner test set. All LLM outputs must be schema-validated and rendered as escaped text; external data and transcripts are untrusted input.


# 10. Acceptance test scenarios

| Test | Expected outcome |
| --- | --- |
| AT-01: ASR mistake | User says 昨日、友達と映画を見ました; ASR produces に. Learner edits transcript to と; a particle error based solely on ASR is withdrawn. |
| AT-02: Valid alternative | Two acceptable Japanese constructions are not incorrectly marked as grammatical failures; optional stylistic suggestion is labeled as such. |
| AT-03: Dictionary lemma | Clicking 食べました yields a pathway to base-form 食べる and associated JMdict meaning. |
| AT-04: Ambiguous lookup | Clicking はし surfaces multiple viable meanings/readings and indicates any context-based selection is tentative. |
| AT-05: Furigana and revision | Ruby readings display on intended kanji; editing the transcript rebuilds spans without misaligned highlights. |
| AT-06: Session error counts | Reply correction/dispute changes a verified grammar issue; session totals and linked turn list match updated data. |
| AT-07: Scope switching | Vocabulary and Grammar switch between entire session and selected reply without leaking other data. |
| AT-08: Replay | A learner can replay original audio and AI example TTS. No pronunciation score appears. |
| AT-09: Access control — *Deferred (ADR 002)* | A different signed-in user cannot access turn audio, transcripts, analysis, or exported data. |
| AT-10: Dictionary availability | With internet access to third-party dictionary websites disabled, locally stored JMdict lookup still works. |
| AT-11: Source attribution | Sources/About displays JMdict EDRDG credit, license, active data version, and upstream links. |
| AT-12: Failure recovery | An ASR/LLM timeout shows actionable retry; saved session and confirmed turns remain intact. |
| AT-13: Nonblocking analysis | Analysis model times out for 30 seconds; the hosted conversation model still responds with Japanese text and TTS audio. |
| AT-14: Independent providers | Changing the analysis-model configuration does not change the live conversation-model setting or frontend code. |
| AT-15: Transcript provenance | Raw ASR, confirmed revision, AI response, and each feedback run retain distinct provenance and applicable model versions. |
| AT-16: No client secrets | No long-lived ASR, TTS, or LLM credentials appear in frontend JavaScript or browser network requests. |
| AT-17: Turn economics | A sample session produces a breakdown of ASR, conversation LLM, TTS, and analysis usage/cost and p50/p95 timing. |
| AT-18: Turn retry idempotency | Retrying the same upload with its idempotency key creates one learner turn, not duplicates. |
| AT-19: Desktop controls | On desktop Chrome/Firefox/Edge, keyboard and mouse access recording, replay, tabs, transcript edits and word popovers at 1280 × 720. |
| AT-20: Established loanword | 新しいアプリを使っています is accepted; アプリ is not automatically criticized as an English borrowing. |
| AT-21: False-friend discipline | マンションに住んでいます is accepted as natural Japanese; dictionary and feedback do not assume “English mansion” was intended. |
| AT-22: Register-sensitive loanword | In an ordinary conversation about evidence, the analyzer may suggest 証拠 instead of エビデンス; in suitable professional jargon the borrowing can be accepted. |
| AT-23: Lexical uncertainty and revisions | Unknown or ambiguous English-looking word is not declared nonexistent solely by JMdict absence; transcript edits invalidate the original lexical assessment. |


# 11. Phased delivery plan

| Phase | Deliverables | Exit criterion |
| --- | --- | --- |
| 0 — Technical spike | Desktop-browser microphone → hosted ASR → fast hosted Japanese LLM → hosted TTS; loanword analyzer and JMdict/Sudachi spike | Japanese end-to-end audio reply; compare latency/cost and verify background feedback independence |
| 1 — MVP (P0) | CPU-hosted FastAPI/Next.js/PostgreSQL + worker; separate configured models; editable transcripts, four views, attribution | P0, architecture, latency, and privacy acceptance tests pass |
| 2 — Quality (P1) | Disputes, saved vocabulary, learner history, phrase-aware audio streaming, benchmarking and model routing tuning | Verified correction precision, latency, and cost targets meet agreed thresholds |
| 3 — Later | Targeted adaptive practice, broader scenarios, WebRTC/speech-to-speech or self-hosted inference experiments | Demonstrated retention and learning value; adapters remain stable |


# 12. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| ASR hallucination/misrecognition | False learner corrections | Raw/confirmed transcript separation; audio replay; revision reanalysis |
| LLM overcorrection | Loss of trust | Verification/abstention, native-reviewed benchmark, feedback dispute loop |
| Loanword false friends or overcorrection | Misleading lexical coaching | Mandatory context-aware lexical checks, JMdict sense references, abstention, native-reviewed examples |
| Tokenization or polysemy errors | Wrong dictionary popup/furigana | Show alternative senses; contextual ranking; user override |
| Prompt and model drift | Nonrepeatable evaluation | Version prompts/models and benchmark every major change |
| Provider latency and cost | Poor live conversation UX | Separate fast response from analysis; track stage timings and cost per voice minute |
| Provider outage / rate limits | Interrupted conversation | Timeouts, bounded retries, quota controls, graceful pending/error feedback and nonblocking analysis |
| TTS chunking artifacts | Unnatural Japanese playback | Start with full-utterance TTS; test phrase-aware streaming before enabling |
| Provider key exposure | Unauthorized spending or data access | Server-only credentials, short-lived scoped client tokens only where required |
| Unauthenticated MVP demo reachable by others (ADR 002) | Anyone with the URL can read all sessions and spend provider budget | Run on localhost/private network; otherwise a shared Caddy basic_auth gate; per-session spend cap; re-enable auth before real users |
| Dictionary license failure | Commercial/release risk | Include attribution and license; review derived export obligations |
| Sensitive audio retention | Privacy risk | User controls, retention policy, encrypted storage, verified deletion workflow |


# 13. Open decisions for implementation

1. Deployment is decided for MVP: desktop/laptop browser client and CPU-hosted Docker Compose application with external ASR/LLM/TTS APIs. Confirm VPS or managed host and target region.
2. Voice transport is decided for MVP: recorded-turn HTTPS. Determine whether the release needs server-sent stage updates; WebRTC and native speech-to-speech are deferred options.
3. Choose and benchmark specific ASR, TTS, fast conversation LLM, stronger analysis LLM, and optional independent verifier behind separate adapters; establish per-session spend limits.
4. User audio retention: confirm the proposed 30-day default and provider-specific data-processing constraints.
5. Grammar taxonomy: start with a curated concept list or generate structured concepts with manual review?
6. Dictionary deployment: Jamdict packaged SQLite as MVP; decide whether to migrate to periodically imported JMdict JSON/XML for greater control.
7. Evaluation: recruit Japanese speakers/learners to label correction quality, including loanword appropriateness, define acceptable coverage, and compare models on Japanese usage and latency.


# 14. Source references and attribution notes

The following are upstream technical resources informing the proposed dictionary and segmentation approach. They are references, not a claim that the application currently implements them.

- EDRDG — JMdict/EDICT project: https://www.edrdg.org/wiki/JMdict-EDICT_Dictionary_Project.html
- EDRDG — Dictionary license and attribution: https://www.edrdg.org/edrdg/licence.html
- Jamdict documentation (SQLite-backed JMdict lookup): https://jamdict.readthedocs.io/en/latest/index.html
- SudachiPy (Japanese tokenization and dictionary forms): https://pypi.org/project/SudachiPy/
- JmdictFurigana (furigana within dictionary words): https://github.com/Doublevil/JmdictFurigana
- JMdict-simplified (optional JSON ingestion): https://github.com/scriptin/jmdict-simplified

