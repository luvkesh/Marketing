"""Hashtags and mentions are read in full in Indic and other scripts (B03)."""

import re

from mos.core.text_length import hashtag_words, hashtags, mention_words, mentions


def test_indic_hashtags_are_whole() -> None:
    text = "#दिवाली #தீபாவளி #عرض_خاص #ক্‍ষ"
    assert hashtag_words(text) == ["#दिवाली", "#தீபாவளி", "#عرض_خاص", "#ক্‍ষ"]
    assert hashtags(text) == 4


def test_hashtag_rules_are_unchanged() -> None:
    sample = "a#b ##c &#39; x #tag#more \uff03全角 # #_x #1 (#paren) @me.@you a@b @x..y"
    old_tags = re.compile(r"(?<![\w&#])[#\uff03]\w+").findall(sample)
    old_mentions = re.compile(r"(?<![\w.@])@\w[\w.]*").findall(sample)
    assert hashtag_words(sample) == old_tags
    assert mention_words(sample) == old_mentions
    assert hashtags("no tags here") == 0
    assert hashtags("दि#x") == 0  # inside a word, after a vowel sign


def test_mentions_keep_marks_and_dots() -> None:
    assert mention_words("hi @दिव्या and @a.b. me@x.com") == ["@दिव्या", "@a.b."]
    assert mentions("@दिव्या") == 1
