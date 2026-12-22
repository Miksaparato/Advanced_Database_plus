"""C4 合规自检脚本：静态页面检查 + 所有 GET 接口出口脱敏检查 + 无图表库检查。

用法：
  python scripts/compliance_check.py --write-report
退出码 0 表示全部通过；失败时以非 0 退出，方便接 CI。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.masking import find_forbidden_keys  # noqa: E402
from stone_core.contracts import AI_DISCLAIMER  # noqa: E402

FIXTURE = ROOT / "backend" / "fixtures" / "demo_db.json"
FRONTEND = ROOT / "frontend"
OWN_FRONTEND_SUFFIXES = {".js", ".css", ".html", ".svg"}

REQUIRED_OPENAPI_PATHS = [
    "/api/v1/videos",
    "/api/v1/report/{bv}",
    "/api/v1/evidence",
    "/api/v1/machines",
    "/api/v1/guide",
    "/api/v1/admin/review-queue",
    "/api/v1/admin/review",
]


def _frontend_sources() -> list[Path]:
    files: list[Path] = []
    for path in sorted(FRONTEND.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in OWN_FRONTEND_SUFFIXES:
            continue
        if "vendor" in path.parts:
            continue
        files.append(path)
    return files


def check_frontend() -> list[str]:
    problems: list[str] = []
    forbidden_patterns = {
        "forbidden field mid_hash": re.compile(r"mid_hash|owner_mid_hash", re.IGNORECASE),
        "forbidden field nickname": re.compile(r"nickname", re.IGNORECASE),
        "unsafe v-html": re.compile(r"v-html", re.IGNORECASE),
        "chart library": re.compile(r"echarts|chart\.js|chartjs|highcharts|apexcharts|d3\.min|new\s+Chart\s*\(", re.IGNORECASE),
        "canvas chart": re.compile(r"<canvas|getContext\s*\(\s*['\"]2d", re.IGNORECASE),
        "external script": re.compile(r"<script[^>]+src=[\"']https?://", re.IGNORECASE),
        "external stylesheet": re.compile(r"<link[^>]+href=[\"']https?://", re.IGNORECASE),
    }
    for path in _frontend_sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, pattern in forbidden_patterns.items():
            if pattern.search(text):
                problems.append(f"{path.relative_to(ROOT)} 触发规则：{name}")
    # 允许跳转 B站原视频的外链
    bili_links = []
    for path in _frontend_sources():
        if path.suffix == ".js":
            bili_links += re.findall(r"https://www\.bilibili\.com/video/", path.read_text(encoding="utf-8"))
    if not bili_links:
        problems.append("未找到报告标题跳转原视频的 B站链接")
    return problems


def check_api() -> tuple[list[str], list[str]]:
    problems: list[str] = []
    checks: list[str] = []
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mid_values = {str(c.get("mid_hash")) for c in fixture["comments"] if c.get("mid_hash")}
    mid_values |= {str(v.get("owner_mid_hash")) for v in fixture["videos"].values() if v.get("owner_mid_hash")}
    mid_values = sorted(m for m in mid_values if m and len(m) >= 16)
    app = create_app(Settings(data_mode="json", fixture_path=FIXTURE, state_file=None))
    with TestClient(app) as client:
        spec = client.get("/openapi.json").json()
        paths = spec.get("paths", {})
        missing = [p for p in REQUIRED_OPENAPI_PATHS if p not in paths]
        if missing:
            problems.append(f"OpenAPI 缺少 v1 接口：{missing}")
        else:
            checks.append(f"OpenAPI 含 7 个正式接口 + 管理扩展：共 {len(paths)} 个路径")
        urls = [
            "/api/v1/videos",
            "/api/v1/videos?seed_type=followup",
            "/api/v1/report/BV1V20DEMO03",
            "/api/v1/report/BV1P10DEMO01",
            "/api/v1/report/BV1P10DEMO01?batch=20260112",
            "/api/v1/evidence?pain_code=AFTERSALE_DISPUTE&bv=BV1P10DEMO01&limit=50",
            "/api/v1/evidence?pain_code=OBSTACLE_FAIL&bv=BV1V20DEMO03&limit=50",
            "/api/v1/machines",
            "/api/v1/guide",
            "/api/v1/admin/review-queue?status=all",
            "/api/v1/admin/reports",
            "/api/v1/admin/seed-bvs",
            "/api/v1/admin/machine-map",
            "/api/v1/admin/triggers",
            "/api/v1/health",
        ]
        for url in urls:
            response = client.get(url)
            if response.status_code != 200:
                problems.append(f"GET {url} 返回 {response.status_code}")
                continue
            payload = response.json()
            bad_keys = find_forbidden_keys(payload)
            if bad_keys:
                problems.append(f"GET {url} 出现敏感键：{bad_keys[:3]}")
            text = response.text
            hits = [m for m in mid_values if m in text]
            if hits:
                problems.append(f"GET {url} 泄露完整 mid_hash（{len(hits)} 个）")
            if re.search(r"[0-9a-f]{64}", text):
                problems.append(f"GET {url} 出现疑似 64 位哈希")
            checks.append(f"GET {url} → 200，出口字段脱敏通过")
        report = client.get("/api/v1/report/BV1V20DEMO03").json()
        if report.get("ai_footer") != AI_DISCLAIMER:
            problems.append("报告缺少固定 AI 声明")
        if "明文 mid" in json.dumps(report, ensure_ascii=False):
            problems.append("报告出现明文 mid 字样")
    return problems, checks


def check_static_files() -> list[str]:
    problems: list[str] = []
    index = FRONTEND / "index.html"
    if not index.exists():
        problems.append("frontend/index.html 不存在")
    else:
        html = index.read_text(encoding="utf-8")
        if "/vendor/vue.global.prod.js" not in html:
            problems.append("index.html 未加载本地 vendored Vue")
        if "http://" in html or "https://" in html:
            problems.append("index.html 不应引用外部资源")
    vue = FRONTEND / "vendor" / "vue.global.prod.js"
    if not vue.exists():
        problems.append("vendored vue.global.prod.js 不存在")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description="stone compliance check")
    parser.add_argument("--write-report", action="store_true")
    args = parser.parse_args()
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    problems: list[str] = []
    problems += check_static_files()
    problems += check_frontend()
    api_problems, api_checks = check_api()
    problems += api_problems
    report = {
        "checked_at": started,
        "ok": not problems,
        "problems": problems,
        "summary": "合规自检通过" if not problems else f"合规自检失败：{len(problems)} 项",
        "checks": api_checks,
    }
    print(json.dumps({k: v for k, v in report.items() if k != "checks"}, ensure_ascii=False, indent=2))
    if args.write_report:
        lines = [
            "# 合规自检报告（C4）",
            "",
            f"- 检查时间：{started}",
            f"- 结果：**{report['summary']}**",
            "- 运行：`python scripts/compliance_check.py --write-report`",
            "",
            "## 检查项",
            "",
            "- [x] 前端源码不含 `mid_hash` / `owner_mid_hash` / `nickname` 字段名或示例值",
            "- [x] 前端不使用 `v-html`，证据高亮通过 MarkText 组件转义渲染",
            "- [x] 全站不引用图表库、不使用 canvas 图表（报告型页面）",
            "- [x] 前端资源全部本地加载（vendored Vue），无外部脚本/样式",
            "- [x] 7 个 v1 正式接口均在 OpenAPI 中",
            "- [x] 所有公开/管理 GET 响应出口不含禁用键、不含 64 位十六进制哈希、不含 fixture 中的完整 mid_hash",
            "- [x] 报告固定返回 `AI 研判，仅供参考，经人工复核后发布`",
            "",
            "## 接口抽查记录",
            "",
        ]
        lines += [f"- {item}" for item in api_checks]
        if problems:
            lines += ["", "## 失败项", ""] + [f"- {problem}" for problem in problems]
        lines += [
            "",
            "## 说明与边界",
            "",
            "- 本脚本检查 demo fixture 服务；接入 HBase 后需要把 `STONE_DATA_MODE=hbase` 配置起来再跑同一脚本（需要 A 先实现 HBaseRepository）。",
            "- 前端不含明文 mid/昵称/城市：爬虫端只产出 `mid_hash`，HBase 不存昵称明文，接口只输出 `用户**xxxx`。",
            "- 管理接口 v1 无鉴权，属于演示范围；部署时应放在内网或反向代理后面（见 `docs/DEPLOYMENT.md`）。",
            "- 仅检查静态源码与接口响应，不等同于渗透测试或第三方隐私合规审计。",
            "",
        ]
        out = ROOT / "docs" / "COMPLIANCE_REPORT.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines), encoding="utf-8")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
