# ADR 031: Style-Bert-VITS2 voices beside VOICEVOX (experimental)

**Status:** Experimental (requested 2026-12-11) · **Date:** 2026-12-11 · **Amends:** ADR 004 (a second local TTS engine), ADR 019 (its voices are offered too)

## Context

VOICEVOX voices sound like anime characters. The learner wanted a more natural voice without new hardware
or a paid service. Style-Bert-VITS2 (JP-Extra) is a Japanese TTS that runs locally and has emotional styles.

## Decision

1. A small local server, `tools/style-bert-vits2` (`make sbv2`, 127.0.0.1:8096), loads every voice under
   `models/voices` with the Japanese BERT (ku-nlp/deberta-v2-large-japanese-char-wwm) on the GPU.
2. With `SBV2_BASE_URL` set, its voices are offered beside VOICEVOX's: IDs start `sbv2-`, and
   `RoutedSpeechSynthesizer` sends them there and every other voice to the main engine. Unset, nothing changes.
3. First voice: JVNV F1 (litagin/style_bert_vits2_jvnv, trained on the JVNV emotional speech corpus), credited
   「Style-Bert-VITS2 / JVNV corpus (CC BY-SA 4.0)」 next to the audio, as VOICEVOX's credits are.
4. For now every line is spoken in the Neutral style. The partner's feeling (ADR 030) is judged only after the
   reply, so it cannot choose the style of that reply without delaying it; see Consequences.

## Test

RTX 5070 Ti (16 GB), beside Gemma 4 12B and Whisper: about 1.7 GB of video memory (14.6 GB in use in all);
0.04–0.16 s per sentence in the library, 0.44 s for a sentence through HTTP; a live session spoke its replies
with it, and the voice sample (3.95 s) was made in 0.17 s. How it sounds has not been judged by a listener here.

Dependencies needed pins: `transformers<5` (5 loads the BERT in float16), `numpy<2` and `setuptools<81`
(pyopenjtalk). PyTorch 2.14.1 (CUDA 13) is reused from the uv cache.

## Consequences

- Another GPU process; with every model loaded about 1.4 GB of the 16 GB is left.
- Emotional styles would need the feeling before the reply is spoken: for example a guess per sentence from its
  words in the TTS path, or the previous reply's feeling. Not decided.
- Only one voice at first; JVNV has F2, M1 and M2 too (about 250 MB each).

## Revision (2026-12-15): two more voices

JVNV F2 (a second woman) and M1 (a man) were added at the learner's request, from the same repository
at revision `205830ca`, with the same credit. Before, a male partner could only get a VOICEVOX voice.
The server loads every voice at start, so it must be restarted after one is added. Their sound has not
been judged by a listener here.
