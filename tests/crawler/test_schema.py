"""成员A · schema / 脱敏 / seed_type 归一化自测。"""
from __future__ import annotations

import hashlib

from crawler import config, schema, util


def test_hash_mid_no_plaintext():
    mid = 987654321
    h = util.hash_mid(mid)
    assert h == hashlib.sha256(f"987654321{config.MID_SALT}".encode()).hexdigest()
    assert len(h) == 64


def test_extract_province():
    assert util.extract_province("IP属地：浙江") == "浙江"
    assert util.extract_province("内蒙古") == "内蒙古"
    assert util.extract_province(None) == ""
    assert util.extract_province("") == ""


def test_normalize_seed_type():
    assert config.normalize_seed_type("review") == "review"
    assert config.normalize_seed_type("unbox") == "unboxing"
    assert config.normalize_seed_type("aftersale") == "followup"
    assert config.normalize_seed_type("随便") == "review"


def test_meta_record_has_owner_mid_hash():
    rec = schema.build_meta_record(
        "BV1xx", {"aid": 1, "title": "t", "desc": "d", "pubdate": 1, "duration": 2,
                  "stat": {"reply": 3}, "owner": {"mid": 42}}, "aftersale",
    )
    assert rec["seed_type"] == "followup"
    assert rec["owner_mid_hash"] == hashlib.sha256(f"42{config.MID_SALT}".encode()).hexdigest()


def test_comment_record_fields_and_refs():
    rec = schema.build_comment_record(
        bv="BV1xx", aid=1, batch="20260105",
        reply={"rpid": 11, "parent": 0, "root": 0, "mid": 2, "ctime": 1700000000,
               "like": 3, "content": {"message": "基站漏水"}, "rcount": 4,
               "reply_control": {"location": "IP属地：浙江"}, "member": {"mid": 2}},
        reply_type="main", owner_mid=99,
    )
    assert rec["parent"] is None and rec["root"] is None  # 主评论 0 → null
    assert rec["location"] == "浙江"
    assert rec["is_up_reply"] is False
    assert len(rec["mid_hash"]) == 64


def test_comment_record_sub_root_kept():
    rec = schema.build_comment_record(
        bv="BV1xx", aid=1, batch="20260105",
        reply={"rpid": 12, "parent": 11, "root": 11, "mid": 3, "ctime": 1, "like": 0,
               "content": {"message": "追评"}, "rcount": 0, "member": {"mid": 3}},
        reply_type="sub", owner_mid=99,
    )
    assert rec["root"] == 11 and rec["parent"] == 11
    assert rec["reply_type"] == "sub"


def test_dm_progress_to_sec():
    rec = schema.build_dm_record("BV1xx", 1, "20260105", {"id": 9, "progress": 123456, "content": "x", "mode": 1})
    assert rec["progress_sec"] == 123 and rec["dm_id"] == 9
