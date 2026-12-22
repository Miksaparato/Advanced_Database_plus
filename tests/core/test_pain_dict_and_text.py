from __future__ import annotations

from pathlib import Path

import pytest

from stone_core.contracts import PAIN_CODES
from stone_core.pain_dict import PainDictError, find_keyword_hits, load_pain_dict, parse_pain_dict
from stone_core.textnorm import (
    EMOJI_PLACEHOLDER,
    is_pure_emoji_or_symbol,
    meaningful_length,
    normalize_text,
)


def test_pain_dict_loads_all_12_codes():
    pd = load_pain_dict()
    assert pd.codes == PAIN_CODES
    assert len(pd.items) == 12
    assert pd.get("BASESTATION_LEAK").weight == 1.5
    assert pd.get("NOISE").weight == 1.0
    assert pd.get("PRICE_BACKSTAB").weight == 0.5
    assert "漏水" in pd.get("BASESTATION_LEAK").keywords


def test_pain_dict_rejects_contract_drift():
    bad = "BASESTATION_LEAK\t漏水\thigh\t漏水\n"
    with pytest.raises(PainDictError):
        parse_pain_dict(bad)


def test_longest_keyword_wins_without_overlap():
    pd = load_pain_dict()
    hits = find_keyword_hits("客服推诿还踢皮球，基站漏水了", pd)
    keywords = [h.keyword for h in hits]
    assert any("推诿" in keyword for keyword in keywords)
    assert "踢皮球" in keywords
    assert "基站漏水" in keywords
    # 被“基站漏水”覆盖的短词“漏水”不应重复出现
    assert keywords.count("漏水") == 0
    for left, right in zip(hits, hits[1:]):
        assert left.end <= right.start


def test_normalize_fullwidth_traditional_punctuation_emoji_and_truncate():
    raw = "  基站漏水了！！！😡😡  ＡＢＣ１２３　維修太貴…… " + "啊" * 600
    out = normalize_text(raw)
    assert "ABC123" in out
    assert "维修太贵" in out
    assert "！！！" not in out
    assert EMOJI_PLACEHOLDER in out
    assert len(out) <= 500
    assert out == normalize_text(out)  # 幂等


def test_emoji_and_short_noise_helpers():
    assert is_pure_emoji_or_symbol(normalize_text("😡😡！！"))
    assert not is_pure_emoji_or_symbol(normalize_text("666"))
    assert meaningful_length(normalize_text("😡 真的 垃圾！！")) == 4


def test_nickname_style_bracket_emoji_is_placeholder_but_body_brackets_kept():
    assert normalize_text("笑哭[doge]") == "笑哭" + EMOJI_PLACEHOLDER
    assert "[保修]" in normalize_text("请看[保修]条款")


def test_truncate_does_not_leave_half_placeholder():
    text = "啊" * 498 + EMOJI_PLACEHOLDER
    out = normalize_text(text)
    assert len(out) <= 500
    assert not out.endswith("[EMO")
