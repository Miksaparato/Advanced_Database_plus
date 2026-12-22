"""生成确定性的合成演示数据（全部人物、mid_hash、评论均为虚构，仅用于 B/C 不依赖 A 的开发）。

产出：
  sample_data/raw/comment/{batch}/{bv}.jsonl
  sample_data/raw/danmaku/{batch}/{bv}.jsonl
  sample_data/raw/bv_meta/{batch}.jsonl

用法：python scripts/build_sample_data.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TZ = ZoneInfo("Asia/Shanghai")
BATCH_OLD = "20260105"
BATCH_NEW = "20260112"
OLD_START = datetime(2026, 1, 1, 12, 0, tzinfo=TZ)
NEW_START = datetime(2026, 1, 8, 12, 0, tzinfo=TZ)
PROVINCES = ["浙江", "上海", "广东", "江苏", "北京", "四川", "湖北", "山东", "福建", "河南", "湖南", "陕西"]

BVS: dict[str, dict[str, Any]] = {
    "BV1P10DEMO01": {
        "model": "P10",
        "aid": 900000001,
        "title": "石头P10三个月长期使用评测：基站漏水和售后避坑实录",
        "desc": "实测三个月，记录基站漏水、维修报价和售后沟通全过程，给准备入手的朋友一个参考。",
        "pubdate": 1760236800,
        "duration": 735,
        "seed_type": "followup",
    },
    "BV1G20DEMO02": {
        "model": "G20S",
        "aid": 900000002,
        "title": "石头G20S开箱上手：第一周真实体验",
        "desc": "开箱、建图、第一次清扫和自清洁体验，优缺点都说说。",
        "pubdate": 1762300800,
        "duration": 612,
        "seed_type": "unboxing",
    },
    "BV1V20DEMO03": {
        "model": "V20",
        "aid": 900000003,
        "title": "石头V20半年追评：避障翻车与缠毛问题汇总",
        "desc": "半年使用追评，汇总避障、缠毛、噪音和售后问题。",
        "pubdate": 1755648000,
        "duration": 918,
        "seed_type": "followup",
    },
    "BV1P20DEMO04": {
        "model": "P20 Pro",
        "aid": 900000004,
        "title": "石头P20 Pro横评：避障、清洁力和售后对比",
        "desc": "同价位横评，重点测试避障、拖地清洁力和售后响应。",
        "pubdate": 1757980800,
        "duration": 1042,
        "seed_type": "review",
    },
}

GENERIC_BODIES = [
    "扫得挺干净的，地板上的浮灰和头发都能吸走，家里养猫也省事。",
    "拖地效果不错，拖完干得也挺快，没有留下明显的水印。",
    "避障挺聪明的，桌腿和拖鞋基本都能绕开，比之前的机器强。",
    "建图很快，户型还原得比较准，房间划分也合理。",
    "噪音比想象中小，晚上运行也不吵，可以接受。",
    "基站自清洁很省心，不用天天手洗拖布，解放双手。",
    "APP操作简单，家里老人也能上手，定时清扫很方便。",
    "自动回充挺准的，没电了会自己回基站，没出过问题。",
    "热风烘干很实用，拖布第二天没有异味，这一点好评。",
    "边角清扫比之前的机器好很多，墙边也能扫到。",
    "吸力够用，地毯上的零食碎屑也能吸干净。",
    "拖布加压不错，厨房地面的油点来回两遍就擦掉了。",
    "续航够用，一百多平的房子一次扫完还能剩不少电。",
    "集尘袋容量挺大的，一个月换一次就行，维护成本不高。",
    "宠物毛清理得很及时，地面看起来清爽多了。",
    "定时清扫很方便，下班回家已经扫完了，幸福感提升。",
    "地毯识别准确，上地毯会自动增压，不会把地毯拖湿。",
    "爬门槛很轻松，卫生间挡水条也能过去，不用手动搬。",
    "语音控制灵敏，喊一声就开始扫地，小朋友很喜欢。",
    "送的基础配件很全，开箱就能用，不用额外买耗材。",
    "包装严实，机器没有磕碰，开箱过程很顺利。",
    "物流很快，第二天就送到了，快递小哥还帮忙搬上楼。",
    "客服解答挺耐心的，上下水预约安装也顺利，体验不错。",
    "外观简洁好看，放在客厅不突兀，家里人都说不错。",
    "拖布抬升功能好用，回充路上不会把刚拖好的地弄湿。",
    "地毯避让做得很好，不会把地毯边卷起来，省心。",
    "扫拖一体省了不少时间，周末终于不用自己拖地了。",
    "耗材价格还算合理，边刷拖布都不贵，长期用没压力。",
    "水箱容量够大，全屋拖完不用中途加水，方便。",
    "清扫路线有规律，不会原地打转，看着就舒服。",
    "家里有宠物和孩子，地面碎屑和猫砂都能清掉，很实用。",
    "基站集尘声音可以接受，自动洗拖布比我手洗还干净。",
    "清扫结束后会自动烘干，第二天没有闷味，好评。",
    "第一次建图稍微慢一点，之后日常清扫速度很快。",
    "扫地和拖地分开的两次运行安排合理，地面更干净。",
    "APP里的禁区设置很灵活，电线区域可以圈起来。",
    "拖地水量可以调，木地板用低水量刚刚好。",
    "吸力档位选择多，地毯和地板切换很顺手。",
    "售后小哥上门安装很准时，讲解也很细致。",
    "用了一段时间没有出问题，整体挺稳定的，推荐。",
    "刚收到货，还在熟悉APP，用一段时间再来追评。",
    "包装完好，外观没有划痕，等周末开始用。",
    "看了很多测评才下单的，希望耐用。",
    "第一次用扫地机，还在研究各种模式，先记录一下。",
    "说明书有点厚，功能还需要慢慢摸索。",
    "目前还在观察，过段时间再来补充长期体验。",
    "物流一般，比预计晚了一天，机器本身还没用。",
    "主要看中自动集尘，实际效果还要验证。",
    "家里有地毯和宠物，后续会重点测这两个场景。",
    "安装师傅上门挺准时，机器刚装好还没开始用。",
    "朋友推荐买的，先给个中评，用久点再说。",
    "颜色和详情页差不多，实际看着挺有质感。",
    "开箱先试了扫地和拖地，地板上有点水，等干后再看效果。",
    "声音和宣传差不多，不算特别安静但能接受。",
    "准备对比一下之前的旧机器，过几天来补详细感受。",
    "还没遇到什么问题，希望后续表现稳定。",
    "家里人觉得操作挺方便，就是APP功能有点多。",
    "拍了开箱视频，包装和配件都齐全，等安装好再试。",
]

DM_BODIES = [
    "又漏水了", "售后太差", "避障又撞墙了", "666", "来了", "支持一下", "哈哈哈",
    "这也太吵了吧", "建图又丢了", "刚买就降价，被背刺了", "充不进电了", "追评：缠毛太严重了",
]


class Builder:
    def __init__(self) -> None:
        self.specs: list[dict[str, Any]] = []
        self.key_to_rpid: dict[tuple[str, str], str] = {}
        self.rpid_next = 7300000000000000

    def add(
        self,
        bv: str,
        batch_from: str,
        content: str,
        *,
        user: str | None = None,
        key: str | None = None,
        root_key: str | None = None,
        is_up_reply: bool = False,
        like: int = 0,
        offset_sec: int = 0,
        reply_type: str | None = None,
    ) -> str:
        self.rpid_next += 1
        rpid = str(self.rpid_next)
        if key:
            self.key_to_rpid[(bv, key)] = rpid
        root_rpid = None
        if root_key is not None:
            root_rpid = self.key_to_rpid[(bv, root_key)]
            reply_type = reply_type or "sub"
        else:
            reply_type = reply_type or "main"
        if user is None:
            user = f"{bv}-auto-{rpid[-6:]}"
        start = OLD_START if batch_from == BATCH_OLD else NEW_START
        ctime = int((start + timedelta(seconds=int(offset_sec))).timestamp())
        self.specs.append(
            {
                "bv": bv,
                "batch_from": batch_from,
                "rpid": rpid,
                "user_key": user,
                "content": content,
                "root_rpid": root_rpid,
                "reply_type": reply_type,
                "is_up_reply": bool(is_up_reply),
                "like": int(like),
                "ctime": ctime,
            }
        )
        return rpid

    def mid_hash(self, user_key: str) -> str:
        return hashlib.sha256(f"stone-demo-user:{user_key}".encode("utf-8")).hexdigest()

    def location(self, user_key: str) -> str:
        return PROVINCES[int(hashlib.md5(user_key.encode()).hexdigest()[:8], 16) % len(PROVINCES)]

    def rows_for(self, batch: str) -> list[dict[str, Any]]:
        active = [spec for spec in self.specs if spec["batch_from"] <= batch]
        rcounts: dict[str, int] = {}
        for spec in active:
            if spec["reply_type"] == "sub" and spec["root_rpid"]:
                rcounts[spec["root_rpid"]] = rcounts.get(spec["root_rpid"], 0) + 1
        rows: list[dict[str, Any]] = []
        for spec in active:
            bv = spec["bv"]
            rows.append(
                {
                    "bv": bv,
                    "aid": BVS[bv]["aid"],
                    "batch": batch,
                    "rpid": int(spec["rpid"]),
                    "parent": int(spec["root_rpid"]) if spec["reply_type"] == "sub" else None,
                    "root": int(spec["root_rpid"]) if spec["reply_type"] == "sub" else None,
                    "reply_type": spec["reply_type"],
                    "mid_hash": self.mid_hash(spec["user_key"]),
                    "ctime": spec["ctime"],
                    "like": spec["like"],
                    "content": spec["content"],
                    "location": self.location(spec["user_key"]),
                    "rcount": rcounts.get(spec["rpid"], 0),
                    "is_up_reply": spec["is_up_reply"],
                }
            )
        return rows


def add_curated(builder: Builder, bv: str, batch_from: str, rows: list[dict[str, Any]], base_offset: int = 0) -> None:
    for idx, row in enumerate(rows):
        builder.add(
            bv,
            batch_from,
            row["content"],
            user=row.get("user", f"{bv}-{batch_from}-{idx}"),
            key=row.get("key"),
            root_key=row.get("root"),
            is_up_reply=row.get("up", False),
            like=row.get("like", 10 + idx),
            offset_sec=base_offset + idx * 1800 + row.get("offset", 0),
        )


def add_generic(builder: Builder, bv: str, batch_from: str, bv_index: int, count: int, start_index: int) -> None:
    model = BVS[bv]["model"]
    pool_len = len(GENERIC_BODIES)
    for i in range(count):
        index = start_index + i
        body = GENERIC_BODIES[(bv_index * 13 + index) % pool_len]
        kind = "用后感" if "刚收到" not in body and "还没" not in body and "观察" not in body and "记录" not in body else "记录"
        day = 3 + ((bv_index * 17 + index * 3) % 160)
        content = f"{model}{kind}（第{day}天）：{body}"
        builder.add(
            bv,
            batch_from,
            content,
            user=f"{bv}-generic-{batch_from}-{i}",
            like=(bv_index * 11 + i * 7) % 29,
            offset_sec=90000 + i * 900 + bv_index * 37,
        )


def add_noise(builder: Builder, bv: str, batch_from: str, batch_tag: str) -> None:
    contents = ["666", "来了", "支持一下", "😡😡", "哈哈哈", ""]
    if batch_from == BATCH_NEW:
        contents = ["666", "来了", "🙂🙂"]
    for i, content in enumerate(contents):
        builder.add(bv, batch_from, content, user=f"{bv}-noise-{batch_tag}-{i}", offset_sec=200000 + i * 10)


def build_curated(b: Builder) -> None:
    # ---------------- BV1P10DEMO01：高售后风险，三月追评 ----------------
    p = "BV1P10DEMO01"
    add_curated(
        b, p, BATCH_OLD,
        [
            {"key": "leak_main", "user": "p10-leak-1", "content": "用了两个月，基站底下全是水，找客服还说是正常冷凝，售后一直推诿", "like": 128},
            {"key": "leak_sub1", "user": "p10-leak-2", "root": "leak_main", "content": "我家也是，基站漏水把地板泡了，售后扯皮半个月还没处理", "like": 45},
            {"key": "repair_main", "user": "p10-repair-1", "content": "换主板报价天价，维修费太贵了，上门还要检测费", "like": 86},
            {"key": "warranty_main", "user": "p10-warranty-1", "content": "刚过保就坏了，客服说人为损坏直接拒保，不给保修", "like": 73},
            {"user": "p10-leak-3", "content": "基站下面都是水，地板都泡了，售后客服说正常，真是无语", "like": 54},
            {"user": "p10-pos-1", "content": "扫得挺干净，家里有猫也没缠毛，拖完地也干得快，整体满意", "like": 32},
            {"user": "p10-pos-2", "content": "基站自清洁很省心，噪音比想象中小，晚上用也不吵", "like": 28},
            {"user": "p10-neu-1", "content": "刚收到货，还在熟悉APP，用一段时间再来追评", "like": 4},
            {"user": "p10-mixed-1", "content": "刚开始用着挺好用的，后来就坏了，也不知道算不算质量问题", "like": 16},
            {"user": "p10-question-1", "content": "请问这个上下水安装会不会漏水啊？有点担心", "like": 9},
            {"user": "p10-ad-1", "content": "别买石头了，追觅吊打石头，谁买谁后悔", "like": 0},
            {"user": "p10-ad-2", "content": "姐妹们冲，领券下单更便宜，点我主页链接有隐藏优惠", "like": 0},
            {"key": "p10_diag_main", "user": "p10-diag-1", "content": "用了一个月，机器偶尔报错，重启后又好了，先观察一下", "like": 7},
            {"user": "p10-up-1", "content": "感谢大家反馈，基站漏水问题我们已经记录并反馈给售后专员，有进展会在评论区更新。", "like": 21, "up": True},
        ],
    )
    add_curated(
        b, p, BATCH_NEW,
        [
            {"user": "p10-leak-new-1", "content": "用了三个月，基站又开始漏水了，地板上全是水渍，售后还是扯皮", "like": 95},
            {"user": "p10-leak-new-2", "root": "leak_main", "content": "更新一下，我也遇到基站渗水，客服依然推诿，售后太差了", "like": 38},
            {"user": "p10-repair-new-1", "root": "repair_main", "content": "补充：检测费加上维修费更贵了，换主板价格天价，真的修不起", "like": 24},
            {"user": "p10-warranty-new-1", "root": "warranty_main", "content": "拒保之后投诉也没用，客服一直敷衍，售后不处理", "like": 19},
            {"user": "p10-quality-new-1", "content": "机器突然报错故障，一直不工作，也充不进电", "like": 70},
            {"user": "p10-price-new-1", "content": "刚买完就降价，预售赠品缩水还不保价，被背刺了", "like": 33},
            {"user": "p10-pos-new-1", "content": "换新后目前用着还行，拖得干净，希望别再出问题", "like": 12},
            {"user": "p10-question-new-1", "content": "建图会不会丢图啊，有没有人遇到过？", "like": 5},
            {"user": "p10-ad-new-1", "content": "淘宝搜石头店铺领大额券，到手价低至1999", "like": 0},
            {"user": "p10-after-new-1", "content": "售后太差了，客服一直推诿不处理，投诉也没人管", "like": 34},
            {"user": "p10-repair-new-2", "content": "刚修好又坏了，维修费贵得离谱，配件还要另收费", "like": 29},
            {"user": "p10-after-new-2", "content": "客服让我自己联系检测点，售后推诿踢皮球，态度太差", "like": 22},
            {"user": "p10-warranty-new-2", "content": "保修期内拒保，说是我人为损坏，真的扯皮", "like": 17},
            {"user": "p10-leak-new-3", "content": "基站又漏水了，售后还不处理，太糟心", "like": 25},
            {"user": "p10-repair-new-3", "content": "修了两次还是故障，维修费快赶上一台新机器了", "like": 19},
            {"user": "p10-after-new-3", "content": "客服敷衍拖延，售后一直踢皮球，真是无语", "like": 15},
            {"user": "p10-repair-new-4", "content": "刚过保主板就坏了，换主板价格天价，修不起", "like": 21},
            {"user": "p10-quality-new-2", "content": "报错故障反复出现，售后说正常，客服态度差", "like": 16},
            {"user": "p10-price-new-2", "content": "降价太狠了，刚买就降价，找客服保价还被敷衍", "like": 14},
            {"user": "p10-after-new-4", "content": "售后投诉无门，客服踢皮球，我再也不买这个牌子", "like": 18},
            {"user": "p10-repair-new-5", "content": "维修费太贵了，换个小配件收费几百，售后还慢", "like": 11},
            {"user": "p10-quality-new-3", "content": "充不进电，送修说主板故障，维修报价太贵了", "like": 13},
            {"user": "p10-leak-new-4", "content": "基站渗水越来越严重，售后扯皮推诿，一直不处理", "like": 23},
            {"user": "p10-warranty-new-3", "content": "机器不工作了，客服说人为损坏不给保修，气死了", "like": 20},
            {"user": "p10-warranty-new-4", "content": "保修被拒，说外观有划痕不保修，售后态度太差", "like": 9},
            {"user": "p10-quality-new-4", "content": "换配件钱花了不少，用了几天又坏了，质量太差", "like": 12},
            {"user": "p10-after-new-5", "content": "售后一直拖延，工单半个月没人理，真后悔买了", "like": 10},
            {"user": "p10-repair-new-6", "content": "刚一过保就出问题，维修费天价，售后还推诿", "like": 8},
            {"user": "p10-after-new-6", "content": "客服和售后都在踢皮球，有问题根本没人处理", "like": 7},
            {"user": "p10-leak-new-5", "content": "基站底下又积水了，售后还说正常，真的很失望", "like": 6},
            {"user": "p10-repair-new-7", "content": "维修价格贵得离谱，配件费检测费加起来太贵了", "like": 5},
        ],
        3600,
    )

    # ---------------- BV1V20DEMO03：避障 / 缠毛 / 噪音，追评集中在楼中楼 ----------------
    v = "BV1V20DEMO03"
    add_curated(
        b, v, BATCH_OLD,
        [
            {"key": "obs_main", "user": "v20-obs-1", "content": "用了两周避障就翻车，天天撞墙还卡沙发底下，太失望了", "like": 210},
            {"key": "obs_sub", "user": "v20-obs-2", "root": "obs_main", "content": "同款，避障完全不行，桌腿都识别不了，售后还说正常", "like": 52},
            {"key": "hair_main", "user": "v20-hair-1", "content": "滚刷缠毛太严重了，每次清理都要剪毛，头发缠得死死的", "like": 160},
            {"key": "hair_sub", "user": "v20-hair-2", "root": "hair_main", "content": "养猫家庭慎入，毛发缠绕滚刷，剪毛剪到崩溃", "like": 48},
            {"key": "noise_main", "user": "v20-noise-1", "content": "噪音太大了，半夜工作像拖拉机一样吵，根本睡不着", "like": 75},
            {"key": "after_main", "user": "v20-after-1", "content": "售后扯皮推诿，客服一直不处理，真的心累", "like": 90},
            {"key": "after_sub", "user": "v20-after-2", "root": "after_main", "content": "我也是，客服敷衍了事，投诉也没结果", "like": 26},
            {"user": "v20-quality-1", "content": "用了一个月就报错故障，死机两次，质量太差了", "like": 66},
            {"user": "v20-nav-1", "content": "建图总是丢图，导航迷路还重复清扫，太蠢了", "like": 58},
            {"user": "v20-pos-1", "content": "避障很灵敏，建图很准，拖得也很干净，目前很满意", "like": 31},
            {"user": "v20-pos-2", "content": "除了偶尔卡住，其他都挺好用的，扫得干净", "like": 9},
            {"user": "v20-mixed-1", "content": "刚到手觉得挺好用的，用了几天就卡住不动了", "like": 15},
            {"user": "v20-question-1", "content": "会不会缠毛啊？家里两只猫有点担心", "like": 8},
            {"user": "v20-ad-1", "content": "别买石头，追觅更香，云鲸吊打石头", "like": 0},
            {"user": "v20-ad-2", "content": "想了解内购价加微：stone999，备注暗号领券", "like": 0},
        ],
    )
    add_curated(
        b, v, BATCH_NEW,
        [
            {"user": "v20-obs-new-1", "content": "升级固件后还是撞桌腿，避障完全不行，太失望了", "like": 88},
            {"user": "v20-obs-new-2", "root": "obs_main", "content": "用了三个月补充：避障越来越差，天天卡床底，售后还说正常", "like": 41},
            {"user": "v20-obs-new-3", "root": "obs_main", "content": "追评：还是吃线压线，连门槛都过不去", "like": 22},
            {"user": "v20-hair-new-1", "content": "半年追评，滚刷还是缠毛，毛发缠绕一点没改善", "like": 61},
            {"user": "v20-hair-new-2", "root": "hair_main", "content": "追评：剪毛剪烦了，滚刷缠得更多了", "like": 20},
            {"user": "v20-noise-new-1", "root": "noise_main", "content": "补一个追评，用久了异响更明显，半夜自动集尘声音大得吓人", "like": 18},
            {"user": "v20-after-new-1", "root": "after_main", "content": "追评，售后还是踢皮球，客服不处理，投诉无门", "like": 24},
            {"user": "v20-quality-new-1", "content": "最近又故障了，充不进电也不工作，质量真的不行", "like": 44},
            {"user": "v20-pos-new-1", "content": "新固件更新后建图快了不少，目前没发现丢图，希望保持", "like": 13},
        ],
        3600,
    )

    # ---------------- BV1G20DEMO02：低风险，正面为主 ----------------
    g = "BV1G20DEMO02"
    add_curated(
        b, g, BATCH_OLD,
        [
            {"user": "g20-pos-1", "content": "开箱第一印象不错，扫得干净，拖地也没有水痕，整体挺满意", "like": 47},
            {"user": "g20-pos-2", "content": "避障很灵敏，建图很准，基站自清洁也很省心，推荐购买", "like": 36},
            {"user": "g20-pos-3", "content": "噪音比想象中小，晚上用也不吵，家里人都说好用", "like": 22},
            {"user": "g20-pos-4", "content": "用了几天，不缠毛，边角也能扫到，比旧机器好用很多", "like": 19},
            {"user": "g20-complaint-1", "content": "厨房重油污拖不干净，要多拖一遍，其他还行", "like": 11},
            {"user": "g20-complaint-2", "content": "集尘时噪音大，不过扫得干净，整体好用", "like": 8},
            {"user": "g20-neu-1", "content": "刚收到货，还在熟悉APP，用一段时间再来追评", "like": 5},
            {"user": "g20-mixed-1", "content": "刚开始用着挺顺手的，后来偶尔会卡住，也不知道正不正常", "like": 6},
            {"user": "g20-question-1", "content": "请问集尘会不会很吵？晚上会不会吵到宝宝？", "like": 9},
            {"user": "g20-ad-1", "content": "淘宝搜石头店铺领大额券，到手价低至1999", "like": 0},
            {"user": "g20-ad-2", "content": "领券下单更划算，链接在评论区", "like": 0},
        ],
    )
    add_curated(
        b, g, BATCH_NEW,
        [
            {"user": "g20-pos-new-1", "content": "追评：用了一个月依然稳定，扫拖都很干净，很满意", "like": 23},
            {"user": "g20-pos-new-2", "content": "建图又快又准，避障基本没撞过，体验不错", "like": 18},
            {"user": "g20-noise-new-1", "content": "集尘站烘干的时候声音有点响，其他还好", "like": 7},
            {"user": "g20-clean-new-1", "content": "拖不干净的情况偶尔有，边角会漏一点，整体可以接受", "like": 6},
            {"user": "g20-pos-new-3", "content": "客服态度不错，售后回访也挺及时，好评", "like": 10},
            {"user": "g20-question-new-1", "content": "这个型号和P20 Pro比哪个更值得买？", "like": 12},
        ],
        3600,
    )

    # ---------------- BV1P20DEMO04：中风险，清洁 / 导航 / 价格 / 售后 ----------------
    q = "BV1P20DEMO04"
    add_curated(
        b, q, BATCH_OLD,
        [
            {"key": "clean_main", "user": "p20-clean-1", "content": "拖不干净，边角全是残留和水痕，贴边也拖不到", "like": 100},
            {"key": "clean_sub", "user": "p20-clean-2", "root": "clean_main", "content": "同感，水痕和拖痕很明显，死角清理不到", "like": 24},
            {"key": "nav_main", "user": "p20-nav-1", "content": "建图总是丢图，导航迷路还重复清扫", "like": 65},
            {"key": "price_main", "user": "p20-price-1", "content": "刚买完就降价，预售赠品缩水还不保价，被背刺了", "like": 80},
            {"key": "price_sub", "user": "p20-price-2", "root": "price_main", "content": "我也被背刺了，保价申请还被客服拒绝", "like": 17},
            {"user": "p20-after-1", "content": "售后推诿踢皮球，维修费还特别贵", "like": 70},
            {"user": "p20-warranty-1", "content": "拒保说人为损坏，不给保修，真是扯皮", "like": 38},
            {"user": "p20-quality-1", "content": "用了两周就报错故障，充不进电", "like": 42},
            {"user": "p20-pos-1", "content": "避障很灵敏，扫得干净，整体好用，满意", "like": 25},
            {"user": "p20-pos-2", "content": "建图很准，拖地也干净，基站自清洁挺省心", "like": 18},
            {"user": "p20-mixed-1", "content": "刚买的时候觉得好用，用了几天就出问题，有点后悔", "like": 14},
            {"user": "p20-question-1", "content": "会不会漏水啊，售后靠谱吗？", "like": 8},
            {"user": "p20-ad-1", "content": "想了解内购价的私我，加微备注暗号领隐藏券", "like": 0},
            {"user": "p20-ad-2", "content": "别买石头了，云鲸吊打石头，更值得", "like": 0},
        ],
    )
    add_curated(
        b, q, BATCH_NEW,
        [
            {"user": "p20-clean-new-1", "content": "追评，拖完还是有水痕和污渍，边角死角还是清不到", "like": 53},
            {"user": "p20-clean-new-2", "root": "clean_main", "content": "用了两个月补充，残留更严重了，拖地不干净，售后也不处理", "like": 21},
            {"user": "p20-nav-new-1", "content": "最近地图丢失更频繁，重建图也失败，导航一直迷路", "like": 33},
            {"user": "p20-price-new-1", "root": "price_main", "content": "降价后客服只给券补偿，保价不给保，还不如退差价", "like": 15},
            {"user": "p20-after-new-1", "content": "售后一直不处理，投诉也没用，客服敷衍", "like": 27},
            {"user": "p20-pos-new-1", "content": "清洁力比之前强了不少，拖得干净，噪声也小，满意", "like": 11},
            {"user": "p20-pos-new-2", "content": "最近用着挺顺手的，导航也准，暂时没发现问题", "like": 9},
        ],
        3600,
    )


def add_spam_and_suspects(b: Builder) -> None:
    # 两个水军账号：各 21 条，同模板、同一 5 分钟窗口、跨两个 BV，全部在首批出现。
    template = "这款扫地机真的太好用了，强烈推荐大家购买！"
    for account_idx, account in enumerate(("shill-account-a", "shill-account-b")):
        for i in range(21):
            bv = "BV1P10DEMO01" if i < 11 else "BV1V20DEMO03"
            b.add(
                bv,
                BATCH_OLD,
                template,
                user=account,
                like=0,
                offset_sec=1000 + account_idx * 7 + i * 8,
            )
    # 一个疑似水军账号：单 BV 21 条同文案，位于 5 分钟窗口内；按公式得分 0.5，进人工复核而不直接判水军。
    suspect_template = "石头G20S性价比很高，推荐购买，用下来很满意。"
    for i in range(21):
        b.add(
            "BV1G20DEMO02",
            BATCH_OLD,
            suspect_template,
            user="suspect-account-c",
            like=0,
            offset_sec=5000 + i * 10,
        )


def add_generic_and_noise(b: Builder) -> None:
    for bv_index, bv in enumerate(BVS):
        add_generic(b, bv, BATCH_OLD, bv_index, 30, 0)
        add_generic(b, bv, BATCH_NEW, bv_index, 9, 30)
        add_noise(b, bv, BATCH_OLD, "old")
        add_noise(b, bv, BATCH_NEW, "new")


def main() -> None:
    parser = argparse.ArgumentParser(description="build synthetic demo raw data")
    parser.add_argument("--out", default=str(ROOT / "sample_data" / "raw"))
    args = parser.parse_args()
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    builder = Builder()
    build_curated(builder)
    add_spam_and_suspects(builder)
    add_generic_and_noise(builder)

    summary: dict[str, Any] = {"batches": [BATCH_OLD, BATCH_NEW], "bvs": {}, "files": 0}
    for batch in (BATCH_OLD, BATCH_NEW):
        rows = builder.rows_for(batch)
        for bv in BVS:
            bv_rows = [r for r in rows if r["bv"] == bv]
            # 人为加入一条重复记录（like 更低），用于验证 job1 去重与 run report。
            if bv_rows:
                duplicate = dict(bv_rows[0])
                duplicate["like"] = 0
                bv_rows_out = bv_rows + [duplicate]
            else:
                bv_rows_out = bv_rows
            path = out / "comment" / batch / f"{bv}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in bv_rows_out) + "\n", encoding="utf-8"
            )
            summary["files"] += 1
            summary["bvs"].setdefault(bv, {})[batch] = {"raw_comments": len(bv_rows_out), "unique_rows": len(bv_rows)}

            # 弹幕：同一批次整批重抓，包含噪声弹幕。
            dm_lines = []
            for dm_idx, content in enumerate(DM_BODIES):
                dm_lines.append(
                    {
                        "bv": bv,
                        "aid": BVS[bv]["aid"],
                        "batch": batch,
                        "dm_id": int(f"88{batch}{dm_idx:02d}") + list(BVS).index(bv),
                        "progress_sec": 12 + dm_idx * 37,
                        "content": content,
                        "mode": 1 + (dm_idx % 3),
                    }
                )
            dm_path = out / "danmaku" / batch / f"{bv}.jsonl"
            dm_path.parent.mkdir(parents=True, exist_ok=True)
            dm_path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in dm_lines) + "\n", encoding="utf-8"
            )
            summary["files"] += 1

        meta_lines = []
        for bv, info in BVS.items():
            count = sum(1 for r in rows if r["bv"] == bv) + 1  # 含重复行，近似 view.stat.reply
            meta_lines.append(
                {
                    "bv": bv,
                    "aid": info["aid"],
                    "title": info["title"],
                    "desc": info["desc"],
                    "pubdate": info["pubdate"],
                    "duration": info["duration"],
                    "reply_total": count,
                    "seed_type": info["seed_type"],
                    "owner_mid_hash": hashlib.sha256(f"demo-up-{bv}".encode()).hexdigest(),
                }
            )
        meta_path = out / "bv_meta" / f"{batch}.jsonl"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in meta_lines) + "\n", encoding="utf-8")
        summary["files"] += 1

    (out.parent / "README.md").write_text(
        "# Synthetic sample data (fictional)\n\n"
        "本目录由 `scripts/build_sample_data.py` 生成，全部 BV(aid)/用户哈希/评论均为虚构，"
        "只用于成员 B/C 在成员 A 的真实爬虫样例到位前开发和回归，不包含任何真实用户信息。\n\n"
        "- `raw/comment/{batch}/{bv}.jsonl`：评论与楼中楼（cumulative snapshot，跨批次保留旧 rpid）\n"
        "- `raw/danmaku/{batch}/{bv}.jsonl`：弹幕\n"
        "- `raw/bv_meta/{batch}.jsonl`：视频元数据\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
