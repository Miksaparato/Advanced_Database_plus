"""在 200 条合成银标评估集上评估规则 v1，并与 keyword-only 基线做消融对比。

用法：
  python evaluation/evaluate.py --write-report
输出：控制台摘要 + evaluation/TUNING_REPORT.md
注意：这是合成开发基准，不替代真实评论三人人工标注。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stone_core.contracts import PAIN_CODES, AFTERSALE_CODES  # noqa: E402
from stone_core.labeling import label_comment  # noqa: E402
from stone_core.pain_dict import codes_present, load_pain_dict  # noqa: E402
from stone_core.sentiment import _NEGATIVE_TERMS, _POSITIVE_TERMS  # noqa: E402
from stone_core.textnorm import normalize_text  # noqa: E402


def base_sentiment(text: str) -> str:
    """v0 基线：词典命中次数直接相减，不做否定/程度/疑问处理，也不处理长词覆盖。"""
    norm = normalize_text(text)
    pos = sum(norm.count(term) for term in set(_POSITIVE_TERMS))
    neg = sum(norm.count(term) for term in set(_NEGATIVE_TERMS))
    if pos > neg:
        return "pos"
    if neg > pos:
        return "neg"
    return "neutral"


def safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    f1 = safe_div(2 * precision * recall, precision + recall)
    return precision, recall, f1


def macro_f1(pairs: list[tuple[str, str]], labels: tuple[str, ...]) -> float:
    scores: list[float] = []
    for label in labels:
        tp = sum(1 for g, p in pairs if g == label and p == label)
        fp = sum(1 for g, p in pairs if g != label and p == label)
        fn = sum(1 for g, p in pairs if g == label and p != label)
        scores.append(prf(tp, fp, fn)[2])
    return sum(scores) / len(scores) if scores else 0.0


def evaluate(items: list[dict], pd) -> dict:
    rows: list[dict] = []
    for item in items:
        gold = item["gold"]
        result = label_comment(item["text"], pd)
        base_sent = base_sentiment(item["text"])
        base_pains = sorted(codes_present(normalize_text(item["text"]), pd))
        rows.append(
            {
                "id": item["id"],
                "text": item["text"],
                "group": item["group"],
                "gold_sentiment": gold["sentiment"],
                "pred_sentiment": result.sentiment,
                "base_sentiment": base_sent,
                "gold_pain": sorted(gold["pain_codes"]),
                "pred_pain": sorted(result.pain_codes),
                "base_pain": base_pains,
                "gold_is_ad": bool(gold.get("is_ad")),
                "pred_is_ad": bool(result.is_ad),
                "pred_ad_type": result.ad_type,
                "gold_ad_type": gold.get("ad_type"),
                "conf": result.conf,
                "evidence": result.evidence_json,
            }
        )
    n = len(rows)
    report: dict = {"n": n}

    for key, pred_key in (("v1", "pred_sentiment"), ("baseline", "base_sentiment")):
        pairs = [(r["gold_sentiment"], r[pred_key]) for r in rows]
        report[f"{key}_sentiment_accuracy"] = safe_div(sum(1 for g, p in pairs if g == p), n)
        report[f"{key}_sentiment_macro_f1"] = macro_f1(pairs, ("pos", "neg", "neutral"))
        report[f"{key}_sentiment_confusion"] = {
            f"{g}->{p}": count for (g, p), count in Counter(pairs).items()
        }

    for key, pred_key in (("v1", "pred_pain"), ("baseline", "base_pain")):
        exact = sum(1 for r in rows if set(r["gold_pain"]) == set(r[pred_key]))
        tp = sum(len(set(r["gold_pain"]) & set(r[pred_key])) for r in rows)
        fp = sum(len(set(r[pred_key]) - set(r["gold_pain"])) for r in rows)
        fn = sum(len(set(r["gold_pain"]) - set(r[pred_key])) for r in rows)
        p, rec, f1 = prf(tp, fp, fn)
        report[f"{key}_pain_exact_accuracy"] = safe_div(exact, n)
        report[f"{key}_pain_micro"] = {"precision": p, "recall": rec, "f1": f1, "tp": tp, "fp": fp, "fn": fn}
        per_code = {}
        for code in PAIN_CODES:
            c_tp = sum(1 for r in rows if code in r["gold_pain"] and code in r[pred_key])
            c_fp = sum(1 for r in rows if code not in r["gold_pain"] and code in r[pred_key])
            c_fn = sum(1 for r in rows if code in r["gold_pain"] and code not in r[pred_key])
            cp, cr, cf = prf(c_tp, c_fp, c_fn)
            per_code[code] = {
                "support": sum(1 for r in rows if code in r["gold_pain"]),
                "tp": c_tp,
                "fp": c_fp,
                "fn": c_fn,
                "precision": cp,
                "recall": cr,
                "f1": cf,
            }
        report[f"{key}_pain_per_code"] = per_code

    # 软广
    ad_tp = sum(1 for r in rows if r["gold_is_ad"] and r["pred_is_ad"])
    ad_fp = sum(1 for r in rows if not r["gold_is_ad"] and r["pred_is_ad"])
    ad_fn = sum(1 for r in rows if r["gold_is_ad"] and not r["pred_is_ad"])
    ap, ar, af = prf(ad_tp, ad_fp, ad_fn)
    report["ad"] = {"precision": ap, "recall": ar, "f1": af, "tp": ad_tp, "fp": ad_fp, "fn": ad_fn}
    ad_type_correct = sum(
        1 for r in rows if r["gold_is_ad"] and r["pred_is_ad"] and r["gold_ad_type"] == r["pred_ad_type"]
    )
    report["ad_type_accuracy_on_gold_ad"] = safe_div(ad_type_correct, sum(1 for r in rows if r["gold_is_ad"]))

    errors = [
        r
        for r in rows
        if r["gold_sentiment"] != r["pred_sentiment"]
        or set(r["gold_pain"]) != set(r["pred_pain"])
        or r["gold_is_ad"] != r["pred_is_ad"]
        or (r["gold_is_ad"] and r["gold_ad_type"] != r["pred_ad_type"])
    ]
    report["errors"] = errors
    report["rows"] = rows
    return report


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def build_report(report: dict, dataset_hash: str) -> str:
    lines: list[str] = []
    lines.append("# 规则 v1 调优报告（合成开发基准）")
    lines.append("")
    lines.append(f"- 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}")
    lines.append(f"- 数据集：`evaluation/annotation_set_200.jsonl`，{report['n']} 条，SHA-256 `{dataset_hash[:16]}…`")
    lines.append("- 数据来源：**synthetic_template_v1（按模板构造的银标）**，`human_reviewed=false`。")
    lines.append("")
    lines.append("> ⚠️ 本报告仅用于规则回归与消融对比，**不能当作项目文档 B4 的 200 条人工评估验收**。")
    lines.append("> 真实人工评估仍需从真实评论分层抽样（每个 pain_code ≥10），由三人按 `ANNOTATION_GUIDE.md` 标注，")
    lines.append("> 对 `annotation_set_200` 的 `human_*` 列或独立文件复核后再出正式报告。")
    lines.append("")
    lines.append("## 1. 总览：规则 v1 vs keyword-only 基线")
    lines.append("")
    lines.append("| 指标 | keyword-only 基线 | 规则 v1 |")
    lines.append("|---|---:|---:|")
    lines.append(
        f"| 情感准确率 | {pct(report['baseline_sentiment_accuracy'])} | {pct(report['v1_sentiment_accuracy'])} |"
    )
    lines.append(
        f"| 情感宏平均 F1 | {report['baseline_sentiment_macro_f1']:.3f} | {report['v1_sentiment_macro_f1']:.3f} |"
    )
    lines.append(
        f"| 痛点标签整条完全匹配准确率* | {pct(report['baseline_pain_exact_accuracy'])} | {pct(report['v1_pain_exact_accuracy'])} |"
    )
    lines.append(
        f"| 痛点标签微平均 Precision | {pct(report['baseline_pain_micro']['precision'])} | {pct(report['v1_pain_micro']['precision'])} |"
    )
    lines.append(
        f"| 痛点标签微平均 Recall | {pct(report['baseline_pain_micro']['recall'])} | {pct(report['v1_pain_micro']['recall'])} |"
    )
    lines.append(
        f"| 痛点标签微平均 F1 | {report['baseline_pain_micro']['f1']:.3f} | {report['v1_pain_micro']['f1']:.3f} |"
    )
    lines.append("")
    lines.append("\\* 整条完全匹配：预测的 pain_code 集合与金标集合完全相等才计为正确（OTHER 也计入）。")
    lines.append("")
    lines.append("基线 = 痛点关键词直接命中（不看情感/否定/疑问）+ 情感词典简单计数（不处理长词覆盖/否定/程度）。")
    lines.append("")
    lines.append("## 2. 软广识别（规则 v1）")
    lines.append("")
    lines.append(
        f"- is_ad：Precision {pct(report['ad']['precision'])} / Recall {pct(report['ad']['recall'])} / F1 {report['ad']['f1']:.3f}"
        f"（TP={report['ad']['tp']}, FP={report['ad']['fp']}, FN={report['ad']['fn']}）"
    )
    lines.append(f"- ad_type（promote/deride/guide）在金标软广上的准确率：{pct(report['ad_type_accuracy_on_gold_ad'])}")
    lines.append("")
    lines.append("## 3. 情感混淆（规则 v1）")
    lines.append("")
    lines.append("| gold → pred | 条数 |")
    lines.append("|---|---:|")
    for key, count in sorted(report["v1_sentiment_confusion"].items()):
        lines.append(f"| {key} | {count} |")
    lines.append("")
    lines.append("## 4. 分 pain_code 指标（规则 v1）")
    lines.append("")
    lines.append("| pain_code | 支持数 | TP | FP | FN | Precision | Recall | F1 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for code in PAIN_CODES:
        c = report["v1_pain_per_code"][code]
        lines.append(
            f"| {code} | {c['support']} | {c['tp']} | {c['fp']} | {c['fn']} | "
            f"{pct(c['precision'])} | {pct(c['recall'])} | {c['f1']:.3f} |"
        )
    lines.append("")
    lines.append("说明：`OTHER` 在 v1 规则里没有关键词（文档 6.5 为 `-`），所以规则无法主动预测 OTHER；")
    lines.append("表中 OTHER recall=0 是**预期局限**，需人工标注或 v2 模型补齐。")
    lines.append("")
    lines.append("## 5. v1 主要调优点（来自错误分析与回归用例）")
    lines.append("")
    lines.append("1. **否定/避免翻转**：『不缠毛』『没有漏水』『防止撞墙』不能算缺陷；前缀 8 字窗口 + 句尾否定（『漏水倒是没有』）。")
    lines.append("2. **A-not-A 问句不当否定**：剔除『会不会/是不是/算不算』等词后再查否定，避免把『算不算质量问题』误翻转。")
    lines.append("3. **避免复合词误判否定**：『不过扫得干净』『非常满意』『特别省心』里的 不/非/别 不是否定。")
    lines.append("4. **正向衰减词**：『噪音比想象中小』『噪音控制得不错』算正面，不能因为含『噪音』就记 NOISE。")
    lines.append("5. **疑问/假设/建议句过滤**：『会不会漏水？』『如果以后漏水』只做低权重情绪，不计入缺陷证据。")
    lines.append("6. **长短词覆盖**：『不推荐』优先于『推荐』，『不干净』优先于『干净』，避免子串重复计分。")
    lines.append("7. **软广精度优先**：普通说『在京东买的』『直播间说……』不判软广；需行动号召短语组合，误报仍进人工复核。")
    lines.append("")
    lines.append("## 6. 当前错误样本（最多 20 条）")
    lines.append("")
    if not report["errors"]:
        lines.append("无。")
    else:
        lines.append("| id | gold | pred | 文本 |")
        lines.append("|---|---|---|---|")
        for r in report["errors"][:20]:
            gold = f"{r['gold_sentiment']} / {','.join(r['gold_pain']) or '-'} / ad={int(r['gold_is_ad'])}"
            pred = f"{r['pred_sentiment']} / {','.join(r['pred_pain']) or '-'} / ad={int(r['pred_is_ad'])}{'(' + str(r['pred_ad_type']) + ')' if r['pred_ad_type'] else ''}"
            text = r["text"].replace("|", "｜")
            lines.append(f"| {r['id']} | {gold} | {pred} | {text} |")
    lines.append("")
    lines.append("## 7. 对验收阈值的含义")
    lines.append("")
    s_acc = report["v1_sentiment_accuracy"]
    p_acc = report["v1_pain_exact_accuracy"]
    lines.append(f"- 情感准确率（合成）{pct(s_acc)}，对照文档 ≥90%：{'达到' if s_acc >= 0.9 else '未达到'}。")
    lines.append(f"- 痛点整条准确率（合成）{pct(p_acc)}，对照文档 ≥85%：{'达到' if p_acc >= 0.85 else '未达到'}。")
    lines.append("- 以上只说明规则在合成边界用例上的行为；真实评论需人工评估集复验后才可写入验收结论。")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=str(ROOT / "evaluation" / "annotation_set_200.jsonl"))
    parser.add_argument("--out-dir", default=str(ROOT / "evaluation"))
    parser.add_argument("--write-report", action="store_true")
    args = parser.parse_args()
    raw_bytes = Path(args.dataset).read_bytes()
    items = [json.loads(line) for line in raw_bytes.decode("utf-8").splitlines() if line.strip()]
    pd = load_pain_dict()
    report = evaluate(items, pd)
    print(
        json.dumps(
            {
                "n": report["n"],
                "v1_sentiment_accuracy": round(report["v1_sentiment_accuracy"], 4),
                "baseline_sentiment_accuracy": round(report["baseline_sentiment_accuracy"], 4),
                "v1_pain_exact_accuracy": round(report["v1_pain_exact_accuracy"], 4),
                "v1_pain_micro": report["v1_pain_micro"],
                "baseline_pain_exact_accuracy": round(report["baseline_pain_exact_accuracy"], 4),
                "ad": report["ad"],
                "errors": len(report["errors"]),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.write_report:
        out = Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "TUNING_REPORT.md").write_text(
            build_report(report, hashlib.sha256(raw_bytes).hexdigest()), encoding="utf-8"
        )
        (out / "eval_details.json").write_text(
            json.dumps({"summary": {k: v for k, v in report.items() if k not in {"rows", "errors"}}, "errors": report["errors"]},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
