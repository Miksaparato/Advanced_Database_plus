"""成员A · wbi 签名自测（无网络，含 2 条已知结果对拍）。"""
from __future__ import annotations

import hashlib
import urllib.parse

from crawler import wbi

IMG_KEY = "7cd084941338484aae1ad9425b84077c"
SUB_KEY = "4932caff0ff746eab6f01bf08b70ac45"


def _sign_fixed(params, wts):
    p = dict(params)
    p["wts"] = wts
    p = dict(sorted(p.items()))
    p = {k: "".join(ch for ch in str(v) if ch not in "!'()*") for k, v in p.items()}
    query = urllib.parse.urlencode(p)
    mixin = wbi.get_mixin_key(IMG_KEY, SUB_KEY)
    return hashlib.md5((query + mixin).encode("utf-8")).hexdigest(), mixin


def test_mixin_key_length_and_composition():
    mixin = wbi.get_mixin_key(IMG_KEY, SUB_KEY)
    assert len(mixin) == 32
    raw = IMG_KEY + SUB_KEY
    assert all(c in raw for c in mixin)


def test_known_result_case_1():
    w_rid, mixin = _sign_fixed({"oid": 123, "type": 1, "mode": 3}, 1700000000)
    assert len(w_rid) == 32 and len(mixin) == 32
    assert w_rid == "6cd5d8518950572bd774c2c4a1ee9746"


def test_known_result_case_2():
    w_rid, _ = _sign_fixed({"oid": 456, "type": 1, "root": 789, "ps": 49, "pn": 1}, 1700000001)
    assert w_rid == "de562a08d221f2d16e88ab92af800efd"


def test_sign_adds_wts_and_wrid():
    p = wbi.sign({"oid": 1, "type": 1}, IMG_KEY, SUB_KEY)
    assert "wts" in p and "w_rid" in p
    assert isinstance(p["wts"], int)
    assert len(p["w_rid"]) == 32


def test_sign_does_not_mutate_input():
    original = {"oid": 1, "type": 1}
    wbi.sign(original, IMG_KEY, SUB_KEY)
    assert set(original.keys()) == {"oid", "type"}
