"""Laughter marks are laughed, not read out; ordinary words with 笑 are left alone."""

from __future__ import annotations

import pytest

from app.domain.laughter import spoken_form


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ("それはすごいね（笑）。", "それはすごいね、あははっ。"),
        ("（笑）", "あははっ"),
        ("笑", "あははっ"),
        ("急にそんなこと言うの？笑", "急にそんなこと言うの？あははっ"),
        ("すごいねwww", "すごいね、あははっ"),
        ("すごいねｗ", "すごいね、あははっ"),
        ("（笑）本当に？", "あははっ、本当に？"),
        ("あはは、最高だね笑", "あはは、最高だね"),
    ],
)
def test_marks_become_a_laugh(written: str, said: str) -> None:
    assert spoken_form(written) == said


@pytest.mark.parametrize(
    "text",
    [
        "よく笑う人だね。",
        "笑顔がいいね。",
        "みんな爆笑。",
        "家のWi-Fiが遅い。",
        "www.example.jp",
        "あはは、わかる。",
    ],
)
def test_words_are_not_touched(text: str) -> None:
    assert spoken_form(text) == text
