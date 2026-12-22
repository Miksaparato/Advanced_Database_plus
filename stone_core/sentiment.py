"""规则情感分析：词典 + 否定翻转 + 程度词 + 疑问/假设降权。

v1 目标不是做通用情感模型，而是稳定识别评论区里的“真实负面/正面/中性”，
尤其是“不缠毛”“没有漏水”“会不会漏水？”这类不能计入缺陷的反例。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

_CLAUSE_DELIMS = set("，,。！？!?；;…\n")

# 否定 / 避免 / 消除类前缀：命中后会把后面 8 个字以内的情感词或痛点词翻转。
_NEGATION_CUES = tuple(
    sorted(
        {
            "并不是", "并非", "不是", "没有", "没能", "不会", "不要", "不用", "不再",
            "从不", "从未", "毫不", "不怎么", "不太", "不至于", "谈不上", "说不上",
            "避免", "防止", "杜绝", "告别", "拒绝", "消除", "解决", "无", "未", "没",
            "别", "勿", "非", "不", "防",
        },
        key=len,
        reverse=True,
    )
)
_NEGATION_WINDOW = 8
# 这些词里含有“不/没/别/非/无”等字，但不是否定（或是固定问句），检测前先剔除。
_NON_NEGATION_TOKENS = (
    "不得不", "不仅", "不但", "不光", "不只", "不过", "不错", "无论", "无比", "无疑", "无所谓",
    "无数", "非常", "非但", "除非", "是非", "非凡", "特别", "分别", "区别", "类别", "性别",
    "个别", "别人", "别的", "别处", "免费", "免不了", "差不多", "忍不住", "舍不得", "巴不得",
    "恨不得", "了不得", "会不会", "是不是", "有没有", "能不能", "要不要", "该不该", "值不值",
    "可不可以", "算不算", "好不好", "行不行",
)
_SUFFIX_NEGATION = ("倒是没有", "也没有", "都没有", "不存在", "没遇到", "未发现", "没出现", "没有")

_SPECULATIVE_PREFIXES = ("如果", "要是", "万一", "担心", "害怕", "希望", "建议", "别买", "不要买", "怕")
_QUESTION_CUES = ("会不会", "能不能", "是不是", "有没有", "要不要", "该不该", "值不值", "哪个好", "怎么样", "如何", "请问", "吗", "呢")

_INTENSIFIERS = ("非常", "特别", "超级", "极其", "十分", "相当", "真的", "太", "很", "超", "巨", "贼", "极", "真", "好", "挺", "蛮")
_DIMINISHERS = ("一点点", "有一点", "有点", "有些", "稍微", "略微", "比较", "还算", "还算", "还", "略")
_CONTRAST_PREFIXES = ("但是", "不过", "然而", "可惜", "结果", "可是", "却", "就是")
_ATTENUABLE_NEGATIVE_TERMS = frozenset({"噪音", "噪声", "声音", "吵"})
_ATTENUATED_POSITIVE_SUFFIX = re.compile(
    r"^[^，,。!！?？\n]{0,10}?(?:小|低|轻|不大|能接受|可以接受|控制得?(?:也|很|比较|挺)?(?:不错|很好|好|理想)|还行|还好)"
)

_POSITIVE_TERMS = """
好评 强烈推荐 推荐购买 值得购买 值得买 推荐 值得 真香 好用 好用到哭 很好用 挺好用 超好用
不错 挺不错 还不错 干净 很干净 拖得干净 扫得干净 省心 省力 省事 方便 顺手 流畅 顺畅 稳定 可靠
给力 优秀 强大 完美 惊喜 惊艳 喜欢 爱了 买对了 真值 很值 划算 性价比高 性价比不错 值这个价
舒服 安静 静音 声音小 噪音小 噪音低 声音不大 很安静 灵敏 精准 很准 准确 识别准 避障好 避障强
避障很灵敏 建图准 建图快 清洁力强 吸力大 服务好 售后好 态度好 响应快 处理及时 解决问题 保修顺利
表扬 点赞 没毛病 没问题 没啥问题 不亏 物超所值 满意 满意极了 省事省力 解放双手 聪明 智能 聪明伶俐
好看 漂亮 高级 质感好 做工好 设计好 省时 省时间 很省心 舒心 放心 安心 靠谱 诚信 细致 贴心 耐心
齐全 很全 顺利 准时 合理 实用 很实用 很快 速度快 速度很快 稳定 有质感 严实 建图很快 建图挺快
建图速度快 导航很准 导航准 导航很稳 导航稳定 避障挺聪明 避障聪明 避障灵敏 避障很灵敏 避障不错 避障很好
""".split()

_NEGATIVE_TERMS = """
差评 很差 太差 好差 差劲 差得离谱 服务差 质量差 效果差 态度差 体验差 售后差 客服差 垃圾 垃圾服务
失望 非常失望 太失望 后悔 后悔死了 后悔买 退货 退款 翻车 踩坑 踩雷 避雷 拉胯 坑人 被坑 好坑 太坑
智商税 上当 被骗 恶心 想吐 无语 生气 气死 烦死 很烦 太烦 糟心 崩溃 离谱 难受 糟糕 烂 烂透 不值得
不划算 不推荐 不行 不好用 不干净 不好 不满意 有问题 出问题 毛病 质量问题 严重 太慢 很慢 慢死 贵
太贵 很贵 贵死 抢钱 不值 套路 忽悠 虚假宣传 货不对板 缺德 没诚信 不靠谱 不省心 不省事 不灵敏
不精准 不准确 不安静 吵 太吵 很吵 吵死 噪音大 声音大 异响 噪音 噪声 漏水 渗水 水渍 湿一地 泡了
坏了 坏掉 故障 报错 死机 宕机 罢工 不工作 充不进 充不上 失灵 卡住 卡死 缠毛 缠发 缠绕 毛发缠绕
拖不干净 扫不干净 擦不干净 不干净 残留 水痕 拖痕 死角 迷路 丢图 重建图 重复清扫 扯皮 推诿 踢皮球
不处理 拒保 人为损坏 不给保 不保修 维修费 天价 收费贵 收费高 背刺 降价 价格跳水 跳水 赠品缩水
血亏 买贵了 漏扫 卡沙发 撞墙 吃线 压线 离线 掉线 连不上 断连 断联 难看 粗糙 廉价 后悔死了 气死了
糟透了 差到离谱 没法用 不能用 用不了 难用 不好使 不转了 不吸了 不干活 不开机 充不进电 充不上电
无法充电 无法开机 开不了机 自动关机 自己关机 噪音感人 太响 很响 声音响 响得 卡顿 迟钝 识别差
坏得很快
""".split()


@dataclass(frozen=True)
class SentimentResult:
    label: str  # pos / neg / neutral
    confidence: float
    score: float
    positive_score: float
    negative_score: float
    matched_terms: tuple[str, ...]
    negated_terms: int
    speculative: bool


def _clause_bounds(text: str, start: int, end: int | None = None) -> tuple[int, int]:
    end_pos = len(text) if end is None else end
    left = start
    while left > 0 and text[left - 1] not in _CLAUSE_DELIMS:
        left -= 1
    right = max(start, end_pos)
    while right < len(text) and text[right] not in _CLAUSE_DELIMS:
        right += 1
    return left, right


def _prefix_window(text: str, start: int, size: int = _NEGATION_WINDOW) -> str:
    left, _ = _clause_bounds(text, start)
    return text[max(left, start - size) : start]


def is_negated(text: str, start: int, end: int | None = None) -> bool:
    """关键词/情感词是否处于否定、避免或消除语义内。"""
    prefix = _prefix_window(text, start)
    for token in _NON_NEGATION_TOKENS:
        prefix = prefix.replace(token, "")
    if any(cue in prefix for cue in _NEGATION_CUES):
        return True
    if end is not None:
        _, right = _clause_bounds(text, start, end)
        suffix = text[end : min(right, end + 6)]
        # 允许少量语气词夹在中间，如“漏水倒是没有”。
        if any(suffix.startswith(cue) or ("没有" in suffix[:4]) for cue in _SUFFIX_NEGATION):
            return True
    return False


@lru_cache(maxsize=8192)
def is_speculative(text: str, start: int, end: int | None = None) -> bool:
    """是否处于疑问、假设或“建议/担心”等非事实陈述内（不可计入缺陷统计）。"""
    left, right = _clause_bounds(text, start, end)
    clause = text[left:right]
    after = text[right : right + 1]
    if after in {"?", "？"}:
        return True
    if any(cue in clause for cue in _QUESTION_CUES):
        return True
    before = text[left:start]
    if any(cue in before for cue in _SPECULATIVE_PREFIXES):
        return True
    return False


@lru_cache(maxsize=1)
def _lexicon() -> tuple[tuple[str, int], ...]:
    merged: dict[str, int] = {}
    for term in _POSITIVE_TERMS:
        if term in merged and merged[term] != 1:
            raise AssertionError(f"lexicon conflict: {term}")
        merged[term] = 1
    for term in _NEGATIVE_TERMS:
        if term in merged and merged[term] != -1:
            raise AssertionError(f"lexicon conflict: {term}")
        merged[term] = -1
    # 长词优先，避免“推荐”抢在“不推荐”前、“干净”抢在“不干净”前。
    return tuple(sorted(merged.items(), key=lambda kv: (-len(kv[0]), kv[0])))


def _intensity(prefix: str) -> float:
    # 只看紧邻情感词之前的一小段，避免“太好用了，就是贵”把贵也升级。
    tail = prefix[-4:]
    if any(word in tail for word in _DIMINISHERS):
        return 0.7
    if tail.endswith(_INTENSIFIERS) or any(tail.endswith(word) for word in _INTENSIFIERS):
        return 1.25
    return 1.0


def analyze_sentiment(text: str) -> SentimentResult:
    """返回情感标签、置信度与可解释的命中词。文本应为 normalize_text 后的内容。"""
    if not text:
        return SentimentResult("neutral", 0.3, 0.0, 0.0, 0.0, (), 0, False)

    selected: list[tuple[int, int, str, int]] = []
    cursor_end = -1
    # 在原文上从长到短找所有词，然后按出现位置做最长匹配（跳过被长词覆盖的位置）。
    candidates: list[tuple[int, int, str, int]] = []
    for term, polarity in _lexicon():
        start = 0
        while True:
            idx = text.find(term, start)
            if idx < 0:
                break
            candidates.append((idx, idx + len(term), term, polarity))
            start = idx + 1
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    selected = []
    cursor = -1
    for start, end, term, polarity in candidates:
        if start < cursor:
            continue
        selected.append((start, end, term, polarity))
        cursor = end

    positive = 0.0
    negative = 0.0
    matched: list[str] = []
    negated_count = 0
    speculative_count = 0
    for start, end, term, polarity in selected:
        matched.append(term)
        left, _ = _clause_bounds(text, start)
        prefix_full = text[left:start]
        if is_speculative(text, start, end):
            # 疑问/假设/建议句里的情绪仍可被记录，但权重极低，不左右整体标签。
            speculative_count += 1
            weight = 0.15
        else:
            weight = _intensity(prefix_full)
        negated = is_negated(text, start, end)
        if negated:
            negated_count += 1
            polarity = -polarity
            weight *= 0.65
        elif polarity < 0 and term in _ATTENUABLE_NEGATIVE_TERMS:
            # “噪音比想象中小 / 噪音控制得不错 / 声音不大”属于正面或中性描述。
            _, right = _clause_bounds(text, start, end)
            suffix = text[end:right]
            if _ATTENUATED_POSITIVE_SUFFIX.search(suffix):
                polarity = 1
                weight *= 0.8
        if polarity > 0:
            positive += weight
        else:
            negative += weight

    score = positive - negative
    margin = abs(score)
    if margin < 0.25:
        label = "neutral"
    elif score > 0:
        label = "pos"
    else:
        label = "neg"

    intended = len(_NEGATIVE_TERMS)  # noqa: F841 - 保持词表引用，避免被误删
    if label == "neutral":
        if not selected:
            left, right = _clause_bounds(text, 0)
            question_like = any(cue in text for cue in _QUESTION_CUES) or text.rstrip().endswith(("?", "？"))
            conf = 0.5 if question_like else 0.6
        else:
            conf = 0.45
            if speculative_count and not any(not is_speculative(text, s, e) for s, e, *_ in selected):
                conf = 0.5
    else:
        conf = 0.55 + 0.12 * min(margin, 2.5) + 0.03 * min(len(selected), 4)
        if positive > 0 and negative > 0:
            conf -= 0.25 * min(positive, negative) / max(positive, negative)
        conf -= 0.04 * negated_count
        if speculative_count:
            conf -= 0.2
        conf = max(0.3, min(0.95, conf))
        if conf < 0.6:
            # 极弱的混合/假设句不强行给出极性。
            if speculative_count and speculative_count == len(selected):
                label = "neutral"
                conf = max(conf, 0.45)

    return SentimentResult(
        label=label,
        confidence=round(conf, 3),
        score=round(score, 3),
        positive_score=round(positive, 3),
        negative_score=round(negative, 3),
        matched_terms=tuple(sorted(set(matched))),
        negated_terms=negated_count,
        speculative=bool(speculative_count and speculative_count == len(selected)),
    )
