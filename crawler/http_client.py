"""成员A · 带频控 / 退避 / 风控处理的 HTTP 客户端（无登录态）。"""
from __future__ import annotations

import logging
import random
import threading
import time

import requests

from . import config, wbi

logger = logging.getLogger("stone.crawler")


class RiskTerminate(Exception):
    """连续 3 次触发风控，当日任务终止。"""


class RateLimiter:
    """单进程全局串行限流：保证任意两次请求间隔 ≥ min_interval + 抖动。"""

    def __init__(self, min_interval=None, jitter=None):
        self.min_interval = min_interval or config.REQ_INTERVAL_MIN
        self.jitter = jitter or config.REQ_INTERVAL_JITTER
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> float:
        with self._lock:
            now = time.time()
            base = max(0.0, self.min_interval - (now - self._last))
            self._last = now + base
        sleep = base + random.uniform(*self.jitter)
        time.sleep(sleep)
        return sleep


class RiskController:
    """风控退避状态机：连续计数，冷却后归零。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = 0
        self.hits = 0  # 累计风控次数（进 run_report）

    def hit(self) -> None:
        with self._lock:
            self._count += 1
            self.hits += 1
            idx = self._count - 1
        if idx == 0:
            logger.warning("触发风控，第 1 次：冷却 10 分钟")
            time.sleep(config.RISK_COOLDOWN_1)
        elif idx == 1:
            logger.warning("触发风控，第 2 次：冷却 1 小时")
            time.sleep(config.RISK_COOLDOWN_2)
        else:
            raise RiskTerminate("连续 3 次触发风控，终止当日任务，请上报组长")

    def reset(self) -> None:
        with self._lock:
            self._count = 0


class HttpClient:
    """封装 requests.Session，注入 wbi 签名与风控处理。"""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(config.DEFAULT_HEADERS)
        self.limiter = RateLimiter()
        self.risk = RiskController()
        self._bootstrapped = False
        self.wbi = wbi.WbiClient(self.get_json)

    def _bootstrap_cookie(self) -> None:
        if self._bootstrapped:
            return
        try:
            self.session.get(config.HOME_URL, timeout=config.REQUEST_TIMEOUT)
        except requests.RequestException:
            pass
        if not self.session.cookies.get("buvid3"):
            try:
                r = self.session.get(config.SPI_URL, timeout=config.REQUEST_TIMEOUT)
                if r.status_code == 200:
                    d = r.json().get("data") or {}
                    for k in ("b_3", "b_4"):
                        if d.get(k):
                            self.session.cookies.set(k, str(d[k]))
            except requests.RequestException:
                pass
        self._bootstrapped = True

    def _request(self, url: str, params: dict) -> "requests.Response":
        self._bootstrap_cookie()
        for attempt in range(config.RETRY_MAX + 1):
            self.limiter.wait()
            try:
                resp = self.session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
            except requests.RequestException:
                if attempt < config.RETRY_MAX:
                    time.sleep(config.RETRY_BASE_BACKOFF ** attempt)
                    continue
                raise
            if resp.status_code in config.HTTP_RISK:
                logger.warning("HTTP %s 风控，退避", resp.status_code)
                self.risk.hit()
                continue
            return resp
        raise RuntimeError(f"请求失败：{url}")

    def get_json(self, url: str, params: dict = None) -> dict:
        while True:
            resp = self._request(url, params or {})
            try:
                data = resp.json()
            except ValueError as e:
                raise ValueError(f"非 JSON 响应 status={resp.status_code}") from e
            if data.get("code") in config.RISK_CODE:
                logger.warning("业务风控 code=%s，退避", data.get("code"))
                self.risk.hit()
                continue
            self.risk.reset()
            return data

    def get_bytes(self, url: str, params: dict = None) -> bytes:
        resp = self._request(url, params or {})
        self.risk.reset()
        return resp.content

    def signed_get(self, url: str, params: dict) -> dict:
        return self.get_json(url, self.wbi.signed(params))
