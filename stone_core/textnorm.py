"""评论文本规范化：全角→半角、繁→简、emoji 占位、标点折叠、截断。

该模块必须是纯函数；Spark UDF 与后端（人工改判重算）共用。
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

MAX_CONTENT_LEN = 500
EMOJI_PLACEHOLDER = "[EMOJI]"

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")

# B 站常见的方括号表情；只替换明确的表情名，避免把「[保修]」这类正文误伤。
_BILI_EMOJI_NAMES = (
    "doge", "笑哭", "捂脸", "滑稽", "吃瓜", "点赞", "赞", "偷笑", "大哭", "流泪",
    "生气", "加油", "OK", "ok", "酸了", "妙啊", "藏狐", "狗头", "呲牙", "委屈",
    "惊吓", "疑惑", "嫌弃", "斜眼笑", "害羞", "思考", "无语", "微笑", "星星眼",
    "惊喜", "鼓掌", "支持", "保佑", "阴险", "奸笑", "酷", "抱拳", "再见", "翻白眼",
    "傲娇", "鼓掌", "抠鼻", "等待", "发财", "难受", "灵魂出窍", "委屈", "热词系列_知识增加",
    "热词系列_打卡", "热词系列_吹爆", "热词系列_好家伙",
)
_BILI_EMOJI_RE = re.compile(
    r"\[(?:" + "|".join(re.escape(name) for name in sorted(set(_BILI_EMOJI_NAMES), key=len, reverse=True)) + r")\]"
)
# Unicode emoji / pictograph ranges（足够覆盖评论区常见 emoji）。
_EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001faff"
    "\U0001f000-\U0001f0ff"
    "\U00002600-\U000027bf"
    "\U0000fe0f\U0000200d\U000020e3"
    "\U0001f1e6-\U0001f1ff"
    "]+"
)
_PUNCT_RUN_RE = re.compile(r"([,.!?;:~\-=_*。，！？；：、…～·])\1+")
_DOT_RUN_RE = re.compile(r"\.{2,}")
_PLACEHOLDER_RUN_RE = re.compile(r"(?:\[EMOJI\]){2,}")


@lru_cache(maxsize=1)
def _t2s_map() -> dict[str, str]:
    path = Path(__file__).resolve().parent / "data" / "t2s_characters.json"
    return json.loads(path.read_text(encoding="utf-8"))


def to_simplified(text: str) -> str:
    mapping = _t2s_map()
    return "".join(mapping.get(ch, ch) for ch in text)


def normalize_text(text: object) -> str:
    """返回落库/模型输入使用的规范文本（≤500 字符）。

    步骤：空值→空串 → NFKC（全角转半角）→ 繁转简 → B站/Unicode emoji 占位
    → 去零宽/控制字符、空白归一 → 连续标点折叠、emoji 占位折叠 → 截断。
    """
    if text is None:
        return ""
    value = str(text)
    value = _ZERO_WIDTH_RE.sub("", value)
    value = _CONTROL_RE.sub("", value)
    value = unicodedata.normalize("NFKC", value)
    value = to_simplified(value)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _BILI_EMOJI_RE.sub(EMOJI_PLACEHOLDER, value)
    value = _EMOJI_RE.sub(EMOJI_PLACEHOLDER, value)
    value = _WHITESPACE_RE.sub(" ", value).strip()
    # NFKC 会把全角逗号/感叹号等变成半角，所以这里只保留一套折叠字符集合。
    value = _PUNCT_RUN_RE.sub(r"\1", value)
    value = _DOT_RUN_RE.sub(".", value)
    value = _PLACEHOLDER_RUN_RE.sub(EMOJI_PLACEHOLDER, value)
    value = value.strip()
    return truncate(value, MAX_CONTENT_LEN)


def truncate(text: str, limit: int = MAX_CONTENT_LEN) -> str:
    """按字符截断，避免把末尾的 ``[EMOJI]`` 占位截成半截。"""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # 若截断点刚好落在占位符中间，剥离不完整的后缀。
    for prefix_len in range(1, len(EMOJI_PLACEHOLDER)):
        partial = EMOJI_PLACEHOLDER[:prefix_len]
        if cut.endswith(partial):
            cut = cut[: -prefix_len]
            break
    return cut.rstrip()


def _is_symbol_char(ch: str) -> bool:
    category = unicodedata.category(ch)
    return category[0] in {"P", "S", "Z", "C"}


def meaningful_length(text: str) -> int:
    """去掉 emoji 占位、标点、符号、空白后的字符数（用于 ≤4 字去噪规则）。"""
    stripped = text.replace(EMOJI_PLACEHOLDER, "")
    return sum(1 for ch in stripped if not _is_symbol_char(ch))


def is_pure_emoji_or_symbol(text: str) -> bool:
    """去掉 emoji 占位后只剩标点/符号/空白（含纯 emoji）。"""
    stripped = text.replace(EMOJI_PLACEHOLDER, "")
    return meaningful_length(stripped) == 0


def normalize_for_simhash(text: str) -> str:
    """simhash 用：在 normalize_text 基础上去掉占位与标点，仅保留汉字/字母/数字。"""
    value = normalize_text(text).replace(EMOJI_PLACEHOLDER, " ")
    return "".join(ch for ch in value if ch.isalnum())


def normalize_province(location: object) -> str:
    """IP 属地只保留省级；已经是省级则原样返回，空值返回空串。

    该函数仅用于读取爬虫输入时的兜底清洗，不用于展示城市。
    """
    if location is None:
        return ""
    value = str(location).strip()
    if not value:
        return ""
    suffixes = ("特别行政区", "自治区", "省", "市")
    for suffix in suffixes:
        if value.endswith(suffix) and len(value) > len(suffix):
            return value[: -len(suffix)]
    return value
