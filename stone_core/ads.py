"""软广 / 导流 / 竞品抹黑规则（v1 关键词 + 人工复核）。

设计取舍：单提“京东/淘宝/优惠/链接”不算软广（真实用户也会说购买渠道）；
必须出现带有行动号召的短语组合才判定 is_ad，降低误杀。
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class AdResult:
    is_ad: bool
    ad_type: str | None  # promote | deride | guide
    confidence: float
    signals: tuple[str, ...]
    score: float


@dataclass(frozen=True)
class _AdRule:
    name: str
    ad_type: str
    weight: float
    pattern: re.Pattern[str]


_RAW_RULES: tuple[tuple[str, str, float, str], ...] = (
    # guide：导流到私域 / 主页 / 评论链接
    ("add_contact", "guide", 0.95, r"(?:加|添加|＋|\+)\s*(?:微信|薇信|v信|vx|wx|v|薇|微)"),
    ("dm_me", "guide", 0.95, r"(?:私我|私信我|私聊我|私信领取|私信发你|私信我领|私我领|dd我|滴我)"),
    ("profile_link", "guide", 0.88, r"(?:点我头像|看我主页|主页有|主页置顶|置顶链接|戳我主页|主页链接|简介有链接)"),
    ("coupon_to_private", "guide", 0.86, r"(?:领券|优惠券|隐藏券|神券|大额券).{0,14}(?:私|加|主页|链接|评论区)"),
    ("link_in_comments", "guide", 0.86, r"(?:评论区.{0,4}(?:有|见|拿)?链接|链接.{0,4}(?:在|见|放).{0,4}(?:评论区|置顶|主页))"),
    # promote：领券带货 / 价格促销 / 电商导购
    ("promo_offer", "promote", 0.8, r"(?:领券|优惠券|优惠码|隐藏券|神券|大额券|返现|返利|暗号|团购价|福利价|到手价|券后价|百亿补贴|全网最低|直播间.{0,6}(?:价|券|福利)|直播间下单)"),
    ("channel_action", "promote", 0.76, r"(?:(?:京东|淘宝|天猫|拼多多|拼夕夕|抖音).{0,14}(?:领券|优惠|下单|链接|搜|店铺|旗舰店|百亿补贴|直播间)|(?:去|打开|上|搜).{0,6}(?:京东|淘宝|天猫|拼多多|拼夕夕|抖音))"),
    ("price_cta", "promote", 0.66, r"(?:比价|转链接|店铺.{0,6}(?:优惠|券|链接|搜)|旗舰店.{0,6}(?:优惠|券|下单)|(?:到手价|券后价|低至).{0,8}\d{2,5})"),
    # deride：竞品抹黑 / 拉踩
    ("dont_buy_stone", "deride", 0.86, r"(?:别买|千万别买|不要买|劝退).{0,8}(?:石头|roborock)"),
    ("competitor_attack", "deride", 0.8, r"(?:追觅|云鲸|科沃斯|戴森|添可|小米|米家|海尔|美的).{0,10}(?:吊打|秒杀|碾压|完爆|甩几条街|差远了|垃圾|才是王|更值得|更香)"),
    ("stone_trash_then_competitor", "deride", 0.9, r"(?:石头|roborock).{0,10}(?:垃圾|智商税|别买|谁买谁后悔).{0,10}(?:追觅|云鲸|科沃斯|戴森|添可|小米|米家)"),
    ("competitor_king", "deride", 0.58, r"(?:追觅|云鲸|科沃斯|戴森|添可|小米|米家).{0,6}(?:才是王道|才是yyds|才是正解)"),
)
_RULES: tuple[_AdRule, ...] = tuple(
    _AdRule(name, ad_type, weight, re.compile(pattern, re.IGNORECASE))
    for name, ad_type, weight, pattern in _RAW_RULES
)
_AD_PRIORITY = {"guide": 0, "promote": 1, "deride": 2}
AD_THRESHOLD = 0.5


def detect_ad(text: str) -> AdResult:
    if not text:
        return AdResult(False, None, 0.0, (), 0.0)
    by_type: dict[str, float] = {}
    signals: list[str] = []
    for rule in _RULES:
        if rule.pattern.search(text):
            by_type[rule.ad_type] = by_type.get(rule.ad_type, 0.0) + rule.weight
            signals.append(rule.name)
    if not by_type:
        return AdResult(False, None, 0.0, (), 0.0)
    # 同类型多条信号累加，但封顶 0.98；类型之间取最高分，平分按 guide/promote/deride。
    best_type = max(by_type, key=lambda t: (by_type[t], -_AD_PRIORITY[t]))
    score = min(0.98, by_type[best_type])
    is_ad = score >= AD_THRESHOLD
    return AdResult(
        is_ad=is_ad,
        ad_type=best_type if is_ad else None,
        confidence=round(score, 3),
        signals=tuple(signals),
        score=round(score, 3),
    )
