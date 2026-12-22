"""成员A · 爬虫 CLI 入口。

用法（在仓库根目录）：
  python -m crawler --bv-file config/seed_bv.csv --batch 20260105 --task meta
  python -m crawler --bv-file config/seed_bv.csv --batch 20260105 --task comment
  python -m crawler --bv-file config/seed_bv.csv --batch 20260105 --task danmaku
  python -m crawler --bv-file config/seed_bv.csv --batch 20260105 --task all

seed_bv.csv 列：bv,seed_type[,title]（seed_type ∈ review|unboxing|followup）。
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys

from . import config, schema, util
from .comments import CommentCrawler
from .danmaku import DanmakuCrawler
from .http_client import HttpClient
from .run_report import RunReport

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger("stone.crawler")


def load_seeds(path):
    seeds = []
    with open(path, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            bv = (row.get("bv") or "").strip()
            if not bv:
                continue
            seeds.append((bv, (row.get("seed_type") or "review").strip()))
    return seeds


def fetch_meta(http, bv, seed_type, batch, report):
    data = http.get_json(config.VIEW_URL, {"bvid": bv})
    if data.get("code") != 0:
        raise RuntimeError(f"view 接口异常 bv={bv} code={data.get('code')}")
    meta = data.get("data") or {}
    rec = schema.build_meta_record(bv, meta, seed_type)
    util.append_jsonl(util.raw_path(config.META_SUBDIR, f"{batch}.jsonl"), rec)
    return meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bv-file", required=True)
    ap.add_argument("--batch", required=True, help="yyyyMMdd")
    ap.add_argument("--task", required=True, choices=["meta", "comment", "danmaku", "all"])
    args = ap.parse_args(argv)

    seeds = load_seeds(args.bv_file)
    if not seeds:
        logger.error("seed_bv 为空")
        return 1
    logger.info("加载 %d 个种子 BV", len(seeds))

    http = HttpClient()
    for bv, seed_type in seeds:
        report = RunReport(args.task, args.batch, bv)
        try:
            meta = fetch_meta(http, bv, seed_type, args.batch, report)
            aid = meta.get("aid")
            owner_mid = (meta.get("owner") or {}).get("mid")
            duration = meta.get("duration") or 0

            if args.task in ("comment", "all"):
                cc = CommentCrawler(http)
                stat = cc.crawl(bv, aid, args.batch, owner_mid, report)
                report.set_watermark(min_ctime=stat["min_ctime"])
                logger.info("bv=%s 主评论=%d 楼中楼=%d", bv, stat["main"], stat["sub"])

            if args.task in ("danmaku", "all"):
                dc = DanmakuCrawler(http)
                n = dc.crawl(bv, aid, args.batch, duration, report)
                report.set_watermark(danmaku=n)
                logger.info("bv=%s 弹幕=%d", bv, n)
        except Exception as e:
            report.incr("bv_fail")
            report.note(f"{type(e).__name__}: {e}")
            logger.error("bv=%s 失败：%s", bv, e)
        report.finish(risk_hits=http.risk.hits)

    logger.info("完成，风控累计 %d 次", http.risk.hits)
    return 0


if __name__ == "__main__":
    sys.exit(main())
