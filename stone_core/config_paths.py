"""查找 config/ 目录：源码运行时按仓库根定位，部署时允许 STONE_CONFIG_DIR 覆盖。"""

from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    env = os.environ.get("STONE_PROJECT_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    # stone_core/config_paths.py -> parents[1] == 仓库根目录
    return Path(__file__).resolve().parents[1]


def config_dir() -> Path:
    env = os.environ.get("STONE_CONFIG_DIR")
    if env:
        return Path(env).expanduser().resolve()
    return project_root() / "config"


def pain_dict_path() -> Path:
    return config_dir() / "pain_dict.txt"


def guide_path() -> Path:
    return config_dir() / "guide.json"
