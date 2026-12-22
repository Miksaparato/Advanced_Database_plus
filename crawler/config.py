"""成员A · 爬虫全局配置：接口地址、频控、风控退避、脱敏盐、输出目录。

所有红线相关参数集中在此，便于组会核查与调参。
"""
from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# 脱敏（红线）：mid 明文不落盘、不进日志。盐从环境变量注入，严禁硬编码明文 mid。
# 注意：owner_mid_hash 的盐值/生成方式需与组长确认（交接文档 §9 待确认项）。
# ---------------------------------------------------------------------------
MID_SALT = os.environ.get("STONE_MID_SALT", "stone-project-salt-v1")

# ---------------------------------------------------------------------------
# seed_type 枚举（契约：review | unboxing | followup）。兼容旧写法做归一化。
# ---------------------------------------------------------------------------
SEED_TYPES = ("review", "unboxing", "followup")
SEED_TYPE_MAP = {
    "review": "review",
    "评测": "review",
    "横评": "review",
    "unbox": "unboxing",
    "unboxing": "unboxing",
    "开箱": "unboxing",
    "aftersale": "followup",
    "followup": "followup",
    "追评": "followup",
    "售后": "followup",
}


def normalize_seed_type(value) -> str:
    key = str(value or "").strip().lower()
    if key in SEED_TYPES:
        return key
    return SEED_TYPE_MAP.get(key, "review")


# ---------------------------------------------------------------------------
# 接口地址
# ---------------------------------------------------------------------------
NAV_URL = "https://api.bilibili.com/x/web-interface/nav"          # 取 wbi key
SPI_URL = "https://api.bilibili.com/x/frontend/finger/spi"         # 取 b_3 / b_4
HOME_URL = "https://www.bilibili.com/"                             # 取 buvid3 / b_nut
VIEW_URL = "https://api.bilibili.com/x/web-interface/view"         # 视频元数据
MAIN_REPLY_URL = "https://api.bilibili.com/x/v2/reply/wbi/main"    # 主评论（wbi）
SUB_REPLY_URL = "https://api.bilibili.com/x/v2/reply/reply"        # 楼中楼
DM_SEG_URL = "https://api.bilibili.com/x/v2/dm/web/seg.so"         # 弹幕分段（protobuf）

# 通用请求头（无登录态；不伪造 UA 硬闯风控）
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
}

# ---------------------------------------------------------------------------
# wbi 签名
# ---------------------------------------------------------------------------
WBI_CACHE_TTL = 30 * 60          # 签名 key 30 分钟自动刷新

# ---------------------------------------------------------------------------
# 频控（红线，逐条执行）
# ---------------------------------------------------------------------------
REQ_INTERVAL_MIN = 2.0           # 单 IP 最小请求间隔（秒）
REQ_INTERVAL_JITTER = (1.5, 4.0)  # 附加随机抖动
MAX_CONCURRENT_BV = 2            # 同一视频任务串行，多视频并发上限
RETRY_MAX = 3                    # 网络错误重试上限
RETRY_BASE_BACKOFF = 2.0         # 指数退避基数（秒）
REQUEST_TIMEOUT = 15             # 单请求超时（秒）

# ---------------------------------------------------------------------------
# 风控退避（红线，逐条执行）
# ---------------------------------------------------------------------------
HTTP_RISK = {412}                # HTTP 层风控状态码
RISK_CODE = {-352, -412}         # 业务层风控 code
RISK_COOLDOWN_1 = 10 * 60        # 第 1 次冷却 10 分钟
RISK_COOLDOWN_2 = 60 * 60        # 第 2 次冷却 1 小时
# 第 3 次：告警并终止当日任务（见 http_client.RiskTerminate）

# ---------------------------------------------------------------------------
# 抓取参数
# ---------------------------------------------------------------------------
MAIN_REPLY_MODE = 3              # 主评论按时间序
SUB_REPLY_PS = 49                # 楼中楼每页条数（接口上限）
DM_SEG_SECONDS = 360             # 每段弹幕时长（秒）= 6 分钟

# ---------------------------------------------------------------------------
# 输出目录（真实数据，不入库/不提交；用 STONE_RAW_DIR 覆盖）
# ---------------------------------------------------------------------------
RAW_DIR = os.environ.get("STONE_RAW_DIR", "raw")
META_SUBDIR = "bv_meta"
COMMENT_SUBDIR = "comment"
DANMAKU_SUBDIR = "danmaku"
REPORT_SUBDIR = "run_report"
