"""跨成员共用的枚举与阈值。改这里等于改契约，请先同步并回写项目文档。"""

from __future__ import annotations

from typing import Final

#: 与项目文档 6.5 完全一致的 12 个痛点枚举（顺序即展示顺序）。
PAIN_CODES: Final[tuple[str, ...]] = (
    "BASESTATION_LEAK",
    "OBSTACLE_FAIL",
    "HAIR_TANGLE",
    "CLEAN_WEAK",
    "NOISE",
    "NAV_ISSUE",
    "AFTERSALE_DISPUTE",
    "WARRANTY_DENY",
    "REPAIR_COST",
    "QUALITY_FAULT",
    "PRICE_BACKSTAB",
    "OTHER",
)

PAIN_CODE_SET: Final[frozenset[str]] = frozenset(PAIN_CODES)

#: 权重档位 → 数值权重（项目文档 6.7：高 1.5 / 中 1.0 / 低 0.5）。
WEIGHT_BY_TIER: Final[dict[str, float]] = {"high": 1.5, "mid": 1.0, "low": 0.5}

#: 售后相关痛点（risk_score 公式里的 aftersale 项）。
AFTERSALE_CODES: Final[frozenset[str]] = frozenset(
    {"AFTERSALE_DISPUTE", "WARRANTY_DENY", "REPAIR_COST"}
)

#: 种子视频的三类 seed_type。
SEED_TYPES: Final[tuple[str, ...]] = ("review", "unboxing", "followup")
SEED_TYPE_LABELS: Final[dict[str, str]] = {
    "review": "评测横评",
    "unboxing": "开箱上手",
    "followup": "追评/长期使用/售后踩坑",
}

#: 水军 / 软广的统计权重与阈值。
INVALID_WEIGHT: Final[float] = 0.2
SHILL_SUSPECT_THRESHOLD: Final[float] = 0.5
SHILL_THRESHOLD: Final[float] = 0.8
LOW_CONF_THRESHOLD: Final[float] = 0.6

#: 水军特征归一化阈值（v1 规则，写入 spark/README.md 与交接文档）。
SHILL_F1_FULL_COUNT: Final[int] = 20  # 单日发评数达到 20 记满分
SHILL_F4_FULL_COUNT: Final[int] = 10  # 任意 5 分钟窗口 10 条记满分
SHILL_WINDOW_SECONDS: Final[int] = 300

#: 风险分等级分界（项目文档 6.6）。
RISK_HIGH_MIN: Final[int] = 70
RISK_MID_MIN: Final[int] = 45
RISK_LEVEL_LABELS: Final[dict[str, str]] = {
    "high": "高危",
    "mid": "中危",
    "low": "低危",
}
RISK_LEVEL_HINTS: Final[dict[str, str]] = {
    "high": "谨慎购买",
    "mid": "关注售后条款",
    "low": "风险较低",
}
CREDIBILITY_WARN_THRESHOLD: Final[float] = 0.3

#: 所有 AI 结论必须携带的固定标注（红线）。
AI_DISCLAIMER: Final[str] = "AI 研判，仅供参考，经人工复核后发布"

#: 会话/批次的时间口径。
BATCH_TIMEZONE: Final[str] = "Asia/Shanghai"

#: 规则引擎版本号；写入 t_comment.cf_a / t_dm.cf_a，便于 A/B 排查口径。
LABEL_VERSION: Final[str] = "rules-v1.1"
RISK_MODEL_VERSION: Final[str] = "risk-v1.1"


def risk_level_for(score: int) -> str:
    """把整数风险分映射为 API 使用的中文等级。"""
    if score >= RISK_HIGH_MIN:
        return RISK_LEVEL_LABELS["high"]
    if score >= RISK_MID_MIN:
        return RISK_LEVEL_LABELS["mid"]
    return RISK_LEVEL_LABELS["low"]


def risk_level_key_for(score: int) -> str:
    """把整数风险分映射为 high / mid / low，方便前端配色。"""
    if score >= RISK_HIGH_MIN:
        return "high"
    if score >= RISK_MID_MIN:
        return "mid"
    return "low"


def tier_weight(tier: str) -> float:
    try:
        return WEIGHT_BY_TIER[tier]
    except KeyError as exc:  # pragma: no cover - 防御性分支
        raise ValueError(f"unknown weight tier: {tier!r}") from exc
