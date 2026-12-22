"""生成 200 条合成评估集（开发/回归基准）。

重要：这不是“200 条人工标注”。它是按模板构造的银标集合，用于：
  1) 每个 pain_code ≥10 条、覆盖否定/疑问/软广等边界；
  2) 在等待真实评论和三人人工标注前，快速回归规则、做 v0→v1 消融。
正式验收仍需按 evaluation/ANNOTATION_GUIDE.md 从真实数据抽样并人工复核。
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PREFIXES = [
    "", "真实体验：", "追评：", "用了半个月：", "必须吐槽一下，", "不吹不黑，",
    "买回来第三天：", "说句实话，", "记录一下，", "给后来人提个醒：", "再次追评：",
    "用了三个月：", "更新：",
]

CODE_CORES: dict[str, list[str]] = {
    "BASESTATION_LEAK": [
        "基站底下全是水，地板都泡了，售后说是正常冷凝",
        "用了两周基站就开始渗水，地板擦都擦不完",
        "上下水装好之后基站漏水，湿了一地",
        "基站漏水把木地板泡得翘起来了",
        "基站下面全是水，渗水越来越严重",
        "刚用一个月基站就积水返水，太糟心了",
        "基站漏水不是小问题，地板全湿了",
        "半夜发现基站漏水，水都流到客厅了",
    ],
    "OBSTACLE_FAIL": [
        "避障就翻车，天天撞墙还卡沙发底下",
        "避障完全不行，桌腿和拖鞋都识别不了",
        "刚用两天就撞家具，线缆也被吃得乱七八糟",
        "总是卡住，地毯边和门槛都过不去",
        "避障功能像摆设，桌脚撞得砰砰响",
        "机器人卡在床底出不来，避障太差了",
        "天天压线吃线，避障根本没用",
        "用了半个月避障越来越差，老是撞门",
    ],
    "HAIR_TANGLE": [
        "滚刷缠毛太严重了，每次清理都要剪毛",
        "养猫家庭慎买，毛发缠绕滚刷，缠得死死的",
        "用了几天滚刷就缠满头发，剪毛剪到崩溃",
        "头发缠在滚刷上根本弄不下来，清理太麻烦",
        "防缠绕是假的，滚刷照样缠毛发",
        "每次扫完都要剪毛，头发缠得一圈又一圈",
        "滚刷缠毛严重，毛发全绕在轴上了",
        "地刷缠头发，吸口也堵了，清理很费劲",
    ],
    "CLEAN_WEAK": [
        "拖不干净，地板上全是残留和水痕",
        "扫不干净，边角的灰尘根本吸不走",
        "拖完有水痕和污渍，清洁力太差了",
        "厨房重油污拖不干净，还得自己返工",
        "边角和死角清理不到，贴边清扫也不行",
        "拖布好像没压力，地面残留很多水渍",
        "猫砂和碎屑都吸不干净，吸力太小了",
        "擦不干净，地板上总有拖痕",
    ],
    "NOISE": [
        "噪音太大了，半夜工作像拖拉机一样吵",
        "声音大得吓人，在客厅说话都听不见",
        "机器异响严重，一直嗡嗡响",
        "半夜自动集尘噪音感人，直接把我吵醒",
        "工作的时候噪音很大，根本没法看电视",
        "刚用几天就有异响，嗡嗡声特别烦",
        "声音太响了，晚上根本不敢开",
        "吵死了，邻居都来敲门问是什么声音",
    ],
    "NAV_ISSUE": [
        "建图总是丢图，导航迷路了还重复清扫",
        "丢了地图以后一直回不去，只能重建图",
        "导航太蠢了，在客厅原地打转",
        "建图不准，房间划分乱成一团",
        "建图失败好几次，老是找不到基站",
        "路线乱走，同一个地方反复清扫",
        "地图丢了好几次，重建地图也失败",
        "导航一直迷路，还漏扫了一大片",
    ],
    "AFTERSALE_DISPUTE": [
        "售后扯皮推诿，客服一直不处理",
        "客服踢皮球，售后投诉也没人管",
        "售后太差了，客服态度差还敷衍我",
        "找客服一直拖延，售后就是不理人",
        "售后一直推诿扯皮，投诉也无门",
        "客服敷衍了事，售后拖了半个月",
        "售后一直不处理，客服还挂我电话",
        "客服态度太差了，售后真的让人无语",
    ],
    "WARRANTY_DENY": [
        "刚过保就拒保，说是我人为损坏",
        "申请保修被拒，售后直接拒保不给保修",
        "客服说人为损坏不在保修范围，拒绝保修",
        "申请保修被拒，说不属于保修范围",
        "保修不认，直接拒绝保修",
        "刚用两个月就不给保修，说进水算人为损坏",
        "过保不赔，保修被拒还说是我自己弄的",
        "明明是质量问题，售后拒保不认账",
    ],
    "REPAIR_COST": [
        "换主板报价天价，维修费太贵了",
        "维修费贵得离谱，上门费和检测费还要另算",
        "配件太贵，换一个滚刷电机收了六百",
        "维修价格虚高，修一次快赶上半台新机",
        "换个配件收费几百，维修成本太高了",
        "收费贵就算了，维修还慢，配件也等了很久",
        "修不起，随便检测一下就要收上门费",
        "维修报价比买新的还贵，太离谱了",
    ],
    "QUALITY_FAULT": [
        "用了两周就报错故障，一直不工作",
        "机器突然死机，重启也没用",
        "刚买一个月就坏了，充不进电",
        "天天罢工，扫到一半就自动关机",
        "电机坏了，机器不转了也不吸了",
        "屏幕一直报错，故障灯闪个不停",
        "用了几天就出问题，充不上电开不了机",
        "扫地机频繁离线，连不上APP还死机",
    ],
    "PRICE_BACKSTAB": [
        "刚买完就降价，被背刺了",
        "价格跳水太快，预售赠品还缩水",
        "才买一周就降了三百，还不保价",
        "买贵了，活动价便宜好多还不给价保",
        "刚收货就降价，保价申请也没用",
        "预售等了半个月，赠品缩水还不保价",
        "降价背刺老用户，以后再也不首发了",
        "价格虚高，赠品还越来越少",
    ],
}

OTHER_TEXTS = [
    "这次购物体验非常糟糕，感觉很失望",
    "真的很后悔买了，完全不值得",
    "整体表现一般，没有宣传的那么好，有点失望",
    "买回来有点失望，不推荐大家购买",
    "体验感很差，真的很无语",
    "感觉被忽悠了，完全不值这个价",
    "产品没有达到预期，挺失望的",
    "用了几天感觉一般，不太推荐",
    "这次购买体验不好，有点后悔",
    "总体感觉很糟糕，不推荐购买",
]

POSITIVE_TEXTS = [
    "这扫地机太好用了，扫得干净又省心，非常满意！",
    "用了三个月没有漏水，也没有异响，很省心",
    "养猫家庭表示真的不缠毛，拖得也很干净",
    "避障很灵敏，建图很准，导航从不迷路",
    "噪音比想象中小，晚上工作也不吵",
    "售后很耐心，客服态度也很好，处理很及时",
    "基站自清洁方便，拖完没有水痕，整体非常满意",
    "吸力很大，地毯上的碎屑一遍就吸干净了，好评",
    "用了一个月很稳定，没有出过故障，推荐购买",
    "价格很划算，性价比高，这次买得很值",
    "安装师傅很准时，APP操作也很简单，省心",
    "扫拖一体太方便了，终于解放双手，真香",
    "家里有宠物，用下来毛发清理得很干净，没有缠绕",
    "拖地效果不错，木地板也没有被弄湿，很满意",
    "物流很快，包装完好，机器做工也不错",
]

NEUTRAL_TEXTS = [
    "今天去公园散步了，天气还可以",
    "刚收到货，说明书有点厚，等周末再研究",
    "请问这个型号的电池容量是多少？",
    "有没有已经买了的朋友，说说实际体验？",
    "看了一下详情页，感觉参数还挺多的",
    "先占个楼，用一段时间再来补充感受",
    "包装盒里有一份快速指南，其他东西还没拆",
    "我还在纠结买哪个颜色，主要有白色和黑色",
    "物流显示明天送到，到时候再来更新",
    "这个评论只是记录一下购买日期",
]

HARD_NEGATIVES: list[tuple[str, str]] = [
    ("养猫半年，滚刷真的不缠毛，清理很省心", "pos"),
    ("用了三个月从来没有漏水，也没有异响", "pos"),
    ("避障非常灵敏，桌腿和拖鞋都能轻松绕开", "pos"),
    ("噪音比想象中小，晚上用也不吵", "pos"),
    ("售后客服很耐心，问题很快就解决了", "pos"),
    ("拖完很干净，没有残留也没有水痕", "pos"),
    ("质量很好，用了一个月完全没出故障", "pos"),
    ("请问这个机器会不会漏水啊？", "neutral"),
    ("如果以后漏水了怎么办？", "neutral"),
    ("有没有人遇到漏水的情况？我还没买", "neutral"),
    ("担心以后会降价，所以一直没下单", "neutral"),
    ("之前用过追觅，现在换石头，客观说各有优缺点", "neutral"),
]

AD_EXAMPLES: list[tuple[str, str, str]] = [
    ("领券下单更便宜，到手价低至1999", "promote", "neutral"),
    ("淘宝搜石头官方店铺领大额券，活动仅限今天", "promote", "neutral"),
    ("想了解内购价的加微：stone999，备注暗号领券", "guide", "neutral"),
    ("点我主页有隐藏优惠券链接，手慢无", "guide", "neutral"),
    ("姐妹们私我领券，评论区置顶链接自取", "guide", "neutral"),
    ("别买石头了，追觅吊打石头，谁买谁后悔", "deride", "neg"),
    ("石头就是垃圾，追觅才是王道", "deride", "neg"),
    ("云鲸吊打石头，石头智商税，别买", "deride", "neg"),
    ("直播间下单送赠品，优惠码找我要", "promote", "neutral"),
    ("想进羊毛群的私我，主页有联系方式", "guide", "neutral"),
]


def build() -> list[dict]:
    items: list[dict] = []
    seq = 0

    def add(text: str, sentiment: str, pain_codes: list[str], *, is_ad: bool = False, ad_type: str | None = None, group: str = "") -> None:
        nonlocal seq
        seq += 1
        items.append(
            {
                "id": f"EVAL-{seq:04d}",
                "text": text,
                "gold": {
                    "sentiment": sentiment,
                    "pain_codes": pain_codes,
                    "is_ad": is_ad,
                    "ad_type": ad_type,
                },
                "group": group,
                "source": "synthetic_template_v1",
                "human_reviewed": False,
            }
        )

    # 11 个具体痛点 × 13 = 143 条；每个 code 都 ≥10。
    for code, cores in CODE_CORES.items():
        for i in range(13):
            text = PREFIXES[i] + cores[i % len(cores)]
            add(text, "neg", [code], group=f"pain:{code}")
    for text in OTHER_TEXTS:
        add(text, "neg", ["OTHER"], group="pain:OTHER")
    for text in POSITIVE_TEXTS:
        add(text, "pos", [], group="positive")
    for text in NEUTRAL_TEXTS:
        add(text, "neutral", [], group="neutral")
    for text, sentiment in HARD_NEGATIVES:
        add(text, sentiment, [], group="hard_negative")
    for text, ad_type, sentiment in AD_EXAMPLES:
        add(text, sentiment, [], is_ad=True, ad_type=ad_type, group=f"ad:{ad_type}")
    assert len(items) == 200, len(items)
    return items


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default=str(ROOT / "evaluation"))
    args = parser.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    items = build()
    with (out / "annotation_set_200.jsonl").open("w", encoding="utf-8") as fh:
        for item in items:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    # 人类标注工作表：留空列供三人填真实数据 / 复核合成集时使用。
    with (out / "annotation_worksheet.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["id", "text", "annotator", "human_sentiment", "human_pain_codes", "human_is_ad", "human_ad_type", "notes"]
        )
        for item in items:
            writer.writerow([item["id"], item["text"], "", "", "", "", "", ""])
    print(json.dumps({"count": len(items), "out_dir": str(out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
