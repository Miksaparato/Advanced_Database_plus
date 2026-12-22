"""成员A · A1 wbi 签名模块（独立 util，最先做）。

算法（以 bilibili-API-collect 的 wbi 文档为准，禁止自行造表）：
1. GET /x/web-interface/nav → data.wbi_img.img_url / sub_url，取文件名去扩展名
   得 img_key、sub_key；
2. 按固定置换表 MIXIN_KEY_ENC_TAB（64→32）重排 img_key+sub_key 得 mixin_key；
3. 请求参数加 wts=当前秒 → 按 key 字典序排序 → 过滤值中的 `!'()*` 四字符 →
   urlencode → md5(query + mixin_key) → w_rid；
4. key 会轮换：签名服务缓存 30 分钟自动刷新。
"""
from __future__ import annotations

import hashlib
import threading
import time
import urllib.parse

from .config import NAV_URL, WBI_CACHE_TTL

# 固定置换表，来自 bilibili-API-collect wbi 文档，禁止改动。
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

_FILTER_CHARS = "!'()*"


def get_mixin_key(img_key: str, sub_key: str) -> str:
    """img_key + sub_key 重排后取前 32 字符。"""
    raw = img_key + sub_key
    return "".join(raw[i] for i in MIXIN_KEY_ENC_TAB)[:32]


def sign(params: dict, img_key: str, sub_key: str) -> dict:
    """对参数字典补 wts / w_rid，返回新字典（不改传入对象）。"""
    p = dict(params)
    p["wts"] = int(time.time())
    p = dict(sorted(p.items()))
    filtered = {
        k: ("".join(ch for ch in v if ch not in _FILTER_CHARS) if isinstance(v, str) else v)
        for k, v in p.items()
    }
    query = urllib.parse.urlencode(filtered)
    mixin_key = get_mixin_key(img_key, sub_key)
    p["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return p


def _name_from_url(url: str) -> str:
    name = (url or "").rsplit("/", 1)[-1]
    return name.split(".", 1)[0]


class WbiClient:
    """签名服务：缓存 img_key/sub_key，TTL 后自动刷新（线程安全）。"""

    def __init__(self, fetch_json, ttl: int = WBI_CACHE_TTL):
        self._fetch = fetch_json
        self._ttl = ttl
        self._lock = threading.Lock()
        self._img_key = ""
        self._sub_key = ""
        self._expire = 0.0

    def _refresh(self) -> None:
        data = self._fetch(NAV_URL, {})
        wbi_img = (data.get("data") or {}).get("wbi_img") or {}
        self._img_key = _name_from_url(wbi_img.get("img_url", ""))
        self._sub_key = _name_from_url(wbi_img.get("sub_url", ""))
        if not self._img_key or not self._sub_key:
            raise RuntimeError(f"nav 接口未返回有效 wbi_img：{wbi_img}")
        self._expire = time.time() + self._ttl

    def keys(self):
        with self._lock:
            if not self._img_key or time.time() >= self._expire:
                self._refresh()
            return self._img_key, self._sub_key

    def signed(self, params: dict) -> dict:
        img, sub = self.keys()
        return sign(params, img, sub)
