"""Sentence segmentation and <think> filtering of streamed replies (ADR 005 slice 2)."""

from __future__ import annotations

import random

import pytest

from app.audio.wav import IncompatibleWav, concat_wav, wav_duration_ms
from app.streaming.text import SentenceSplitter, ThinkFilter
from tests.audio_samples import wav


def split_all(deltas: list[str], **kw: int) -> list[str]:
    s = SentenceSplitter(**kw)
    out: list[str] = []
    for d in deltas:
        out += s.feed(d)
    return out + s.flush()


REPLY = "いらっしゃいませ！ご注文は「天ぷら定食」ですね。お飲み物はいかがですか？"
SENTENCES = ["いらっしゃいませ！", "ご注文は「天ぷら定食」ですね。", "お飲み物はいかがですか？"]


def test_splits_japanese_sentences_and_keeps_text() -> None:
    assert split_all([REPLY]) == SENTENCES


@pytest.mark.parametrize("seed", range(20))
def test_any_delta_boundaries_give_the_same_sentences(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - test data
    cuts = sorted(rng.sample(range(1, len(REPLY)), 8))
    deltas = [REPLY[a:b] for a, b in zip([0, *cuts], [*cuts, len(REPLY)], strict=True)]
    assert split_all(deltas) == SENTENCES


def test_emits_a_sentence_as_soon_as_the_next_character_arrives() -> None:
    s = SentenceSplitter()
    assert s.feed("はい。") == []  # a closing bracket or more punctuation may still follow
    assert s.feed("どう") == ["はい。"]
    assert s.feed("ぞ") == []
    assert s.flush() == ["どうぞ"]


def test_keeps_closing_quote_with_its_sentence() -> None:
    assert split_all(["「そうですか。", "」と言いました。"]) == ["「そうですか。」", "と言いました。"]


def test_line_breaks_and_ascii_punctuation_end_sentences() -> None:
    assert split_all(["はい\nどうぞ!次"]) == ["はい", "どうぞ!", "次"]


def test_run_on_sentence_is_cut_at_last_comma_before_the_limit() -> None:
    text = "あ" * 30 + "、" + "い" * 20 + "、" + "う" * 30 + "。"
    whole = split_all([text], max_chars=60)
    assert whole[0] == "あ" * 30 + "、" + "い" * 20 + "、"
    assert "".join(whole) == text
    assert split_all(list(text), max_chars=60) == whole  # character by character


def test_run_on_without_comma_waits_for_the_end() -> None:
    assert split_all(["あ" * 80]) == ["あ" * 80]


@pytest.mark.parametrize("seed", range(20))
def test_think_blocks_are_removed_across_any_boundaries(seed: int) -> None:
    text = "<think>考え中…\n英語で</think>こんにちは。<think>x</think>元気ですか？"
    rng = random.Random(seed)  # noqa: S311 - test data
    cuts = sorted(rng.sample(range(1, len(text)), 10))
    f = ThinkFilter()
    out = "".join(f.feed(text[a:b]) for a, b in zip([0, *cuts], [*cuts, len(text)], strict=True))
    assert out + f.flush() == "こんにちは。元気ですか？"


def test_think_filter_passes_lookalike_text_and_drops_unclosed_block() -> None:
    f = ThinkFilter()
    assert f.feed("a <thin") == "a "
    assert f.feed("g> b") == "<thing> b"
    f2 = ThinkFilter()
    assert f2.feed("はい<think>未完") == "はい"
    assert f2.flush() == ""


def test_concat_wav_joins_frames_and_rejects_mixed_formats() -> None:
    a, b = wav(0.5), wav(0.25)
    joined = concat_wav([a, b])
    assert wav_duration_ms(joined) == 750
    with pytest.raises(IncompatibleWav):
        concat_wav([a, wav(0.5, rate=24000)])
    with pytest.raises(IncompatibleWav):
        concat_wav([a, b"not a wav"])
