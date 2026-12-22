"""成员A · A-5：批次触发消费 worker（骨架）。

消费 P4 后台 `/admin/batches/trigger` 入队的 queued 触发记录，串起：
  爬虫 → job1_clean → job2_label → job3_risk → job4_diff → load_hbase_plans，
并回写 running/succeeded/failed 状态与 run_report 摘要。

说明：本脚本是编排骨架，子命令路径与 Spark/Hadoop 环境相关（见 spark/README.md），
部署时按实际路径/环境变量补全（下方 TODO）。失败不标记成功，日志保留给组长。

用法（仓库根）：
  python scripts/trigger_worker.py --state runtime/hbase_admin_state.json --once
  python scripts/trigger_worker.py --state runtime/hbase_admin_state.json            # 轮询
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"triggers": []}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{__import__('os').getpid()}")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def run_step(cmd: list[str], cwd: Path) -> tuple[bool, str]:
    """执行一个子命令，返回 (成功, 输出摘要)。失败不抛，交由上层置 failed。"""
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired as e:
        return False, f"超时：{e}"
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    summary = out[-2000:] if out else (err[-2000:] if err else "")
    return proc.returncode == 0, summary


def process_trigger(trigger: dict, args) -> None:
    batch = trigger.get("batch")
    bvs = trigger.get("bvs") or []
    if not batch or not bvs:
        trigger["status"] = "failed"
        trigger["note"] = "触发记录缺少 batch 或 bvs"
        return

    steps = [
        # TODO(A): 按部署环境补全路径。--bv-file 用正式白名单 config/seed_bv.csv。
        (["python", "-m", "crawler", "--bv-file", str(ROOT / "config" / "seed_bv.csv"),
          "--batch", batch, "--task", "all"], ROOT),
        (["python", "spark/jobs/job1_clean.py", "--batch", batch,
          "--raw-root", str(ROOT / "raw"), "--output-root", str(ROOT / args.output_root)], ROOT),
        (["python", "spark/jobs/job2_label.py", "--batch", batch,
          "--output-root", str(ROOT / args.output_root)], ROOT),
        (["python", "spark/jobs/job3_risk.py", "--batch", batch,
          "--output-root", str(ROOT / args.output_root)], ROOT),
        (["python", "spark/jobs/job4_diff.py", "--batch", batch,
          "--output-root", str(ROOT / args.output_root)], ROOT),
        (["python", "scripts/load_hbase_plans.py", "--batch", batch,
          "--plans-root", str(ROOT / args.output_root)], ROOT),
    ]

    for cmd, cwd in steps:
        ok, summary = run_step(cmd, cwd)
        if not ok:
            trigger["status"] = "failed"
            trigger["note"] = f"步骤失败：{' '.join(cmd)}\n{summary}"
            trigger["finished_at"] = now_iso()
            return
    trigger["status"] = "succeeded"
    trigger["note"] = "全链路完成"
    trigger["finished_at"] = now_iso()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default=str(ROOT / "runtime" / "hbase_admin_state.json"))
    ap.add_argument("--output-root", default="spark/output")
    ap.add_argument("--once", action="store_true", help="只处理一轮后退出")
    ap.add_argument("--interval", type=int, default=30, help="轮询间隔（秒）")
    args = ap.parse_args()

    state_path = Path(args.state)
    while True:
        state = load_state(state_path)
        pending = [t for t in state.get("triggers", []) if t.get("status") == "queued"]
        if pending:
            print(f"[{now_iso()}] 发现 {len(pending)} 个 queued 触发", file=sys.stderr)
        for trigger in pending:
            trigger["status"] = "running"
            trigger["started_at"] = now_iso()
            save_state(state_path, state)
            try:
                process_trigger(trigger, args)
            except Exception as e:  # noqa: BLE001
                trigger["status"] = "failed"
                trigger["note"] = f"{type(e).__name__}: {e}"
                trigger["finished_at"] = now_iso()
            save_state(state_path, state)
        if args.once:
            break
        time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
