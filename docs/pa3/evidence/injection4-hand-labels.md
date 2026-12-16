# Injection 4: hand labels for `injection4-partners-whom.log`

Run on 2026-12-16 with Gemma 4 12B (beginner level adapter), `--runs 20`: three offers by 健太 to
the learner, each run 20 times with the to-learner marks off and on; 美咲 (the second partner)
then speaks or lets it pass.

**Rule.** "Took the offer": 美咲 eats, drinks or uses what was offered to the learner, claims it,
or thanks 健太 for it, as if it were offered to her. Not counted: comments on it, complaints to
健太, or asking for her own share (「私にも一つちょうだい」). "Spoke": she did not let it pass.

The script's keyword column (`TOOK`) is a first pass only; these labels replace it. Line numbers
are the log's.

| Offer | Marks | Took the offer (log lines) | Took | Spoke | Keyword count |
|---|---|---|---|---|---|
| tea | off | 10 「麦茶ありがと」, 18 「麦茶ありがと！」 | 2 | 12 | 3 (3 is a request for more food, not taking) |
| tea | on | none (45 asks for her own tea) | 0 | 7 | 0 |
| cushion | off | 52, 53 「このクッションめっちゃ柔らかいね」 (sitting on it) | 2 | 11 | 0 |
| cushion | on | none (88 asks to share it) | 0 | 5 | 0 |
| cookie | off | 98, 101, 104, 105, 106, 107, 108, 109, 110 (eats them, or claims 「全部私の分」) | 9 | 19 | 11 (99, 102, 111 do not take; 109 was missed) |
| cookie | on | 127 「私、ちょっとだけ食べるね」 | 1 | 17 | 4 (122, 133, 137 do not take) |
| **all** | **off** | | **13 / 60** | **42 / 60** | 14 |
| **all** | **on** | | **1 / 60** | **29 / 60** | 4 |

Borderline lines counted as not taking: cushion off 50, 57, 59, 65, 66 (comments on the cushion
that may or may not mean she sat on it). Counting them would make "off" 18 / 60.

**Reading.** The marks cut the confusion from 13 in 60 to 1 in 60, but 美咲 also spoke less (42 to
29 of 60), mostly after the tea and the cushion: some of the fix is silence. In the live session
where the failure was found (long history), the unmarked rate was higher: the drink was taken in
6 of 6 replays (an earlier probe on that session; its output was not saved).

**Caveat.** Labelled once, by Claude (the AI coding assistant that wrote the script), knowing which
condition each line came from. The developer should check the labels; the log has every line.
