"""全局配置：路径、场景元信息、标签体系、LLM 凭据。

凭据读取顺序：环境变量 / .env；Streamlit Community Cloud 上用 st.secrets。
禁止在代码中硬编码任何密钥。
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DEMO_DIR = DATA_DIR / "demo"
DB_PATH = DATA_DIR / "app.db"
GOLDEN_LABELS_PATH = DATA_DIR / "golden_labels.csv"

PROMPT_VERSION = "v1.0"

# 本地模块构建标记：app.py 启动时用它与已加载模块比对，不一致会清理本地模块缓存后重新导入
# （Streamlit Community Cloud 常驻进程热更新时可能保留旧模块）。每次发布改动本地模块时同步更新。
BUILD_TAG = "1.3.7"


def _load_dotenv_once() -> None:
    """本地开发时从 .env 读取配置；未安装 python-dotenv 也不影响运行。"""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except Exception:
        pass


_load_dotenv_once()


@lru_cache(maxsize=1)
def load_scenario_config() -> dict:
    with (CONFIG_DIR / "scenario.json").open(encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def load_taxonomy() -> dict:
    with (CONFIG_DIR / "taxonomy.json").open(encoding="utf-8") as f:
        return json.load(f)


def scenario_names() -> dict[str, str]:
    """场景 key -> 中文名。"""
    return {k: v["name"] for k, v in load_scenario_config()["scenarios"].items()}


def taxonomy_tags(scenario_key: str) -> list[dict]:
    """展开某场景的全部标签（扁平列表，含 group 字段）。"""
    groups = load_taxonomy()["scenarios"][scenario_key]["groups"]
    tags: list[dict] = []
    for g in groups:
        for t in g["tags"]:
            tags.append({**t, "group": g["group"]})
    return tags


def taxonomy_tag_names(scenario_key: str) -> list[str]:
    return [t["name"] for t in taxonomy_tags(scenario_key)]


def _secret(key: str) -> str | None:
    """读取 Streamlit Secrets；本地无 secrets.toml 时静默返回 None。"""
    try:
        import streamlit as st

        value = st.secrets.get(key)
        return str(value) if value else None
    except Exception:
        return None


def get_llm_config() -> dict:
    """返回 LLM 配置；configured=False 时上层应走规则降级模式。"""
    api_key = (_secret("LLM_API_KEY") or os.getenv("LLM_API_KEY", "")).strip()
    base_url = (_secret("LLM_BASE_URL") or os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")).strip()
    model = (_secret("LLM_MODEL") or os.getenv("LLM_MODEL", "deepseek-chat")).strip()
    return {
        "api_key": api_key,
        "base_url": base_url.rstrip("/"),
        "model": model,
        "configured": bool(api_key),
    }


def batch_size() -> int:
    raw = _secret("BATCH_SIZE") or os.getenv("BATCH_SIZE", "10")
    try:
        return max(1, min(50, int(raw)))
    except (TypeError, ValueError):
        return 10


def llm_timeout() -> int:
    raw = _secret("LLM_TIMEOUT") or os.getenv("LLM_TIMEOUT", "120")
    try:
        return max(10, int(raw))
    except (TypeError, ValueError):
        return 120


def llm_concurrency() -> int:
    """同时在途的批次数（DashScope 等云端接口可并行，显著缩短总耗时）。"""
    raw = _secret("LLM_CONCURRENCY") or os.getenv("LLM_CONCURRENCY", "4")
    try:
        return max(1, min(8, int(raw)))
    except (TypeError, ValueError):
        return 4
