"""成员A · 通用工具：脱敏哈希、省级提取、JSONL 落盘、目录准备。"""
from __future__ import annotations

import hashlib
import json
import os

from . import config

# 34 个省级行政区（用于 IP 属地只保留省级）
PROVINCES = {
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾",
    "内蒙古", "广西", "西藏", "宁夏", "新疆", "香港", "澳门",
}


def hash_mid(mid) -> str:
    """mid 脱敏哈希：SHA256(str(mid) + 项目盐)。明文 mid 不出现在返回值、不落盘。"""
    raw = f"{mid}{config.MID_SALT}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def extract_province(location) -> str:
    """从 B 站 IP 属地字符串只保留省级。"""
    if not location:
        return ""
    s = str(location).replace("IP属地：", "").replace("IP属地:", "").strip()
    for p in PROVINCES:
        if p in s:
            return p
    s = s.split("·")[0].split(" ")[0].strip()
    return s[:8]


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def raw_path(*parts: str) -> str:
    """raw/<subdir>/<batch>/<file> 目录，自动创建。"""
    d = ensure_dir(os.path.join(config.RAW_DIR, *parts[:-1]))
    return os.path.join(d, parts[-1])


def append_jsonl(path: str, record: dict) -> None:
    """JSON Lines：一行一条，utf-8，不缩进。"""
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
