"""生成 3 套示例数据的预计算结果（data/demo/<scenario>_result.json）。

- 配置了 LLM_API_KEY：走真实批量抽取（结果缓存到 data/app.db，可重复利用）。
- 没有 Key：自动使用规则降级引擎生成，meta.mode = "rule"，页面会明确标注。
- 生成结果只含「评论级 + 方面级」抽取记录；所有指标在看板打开时由 analytics 实时计算。

用法：
    python scripts/precompute_demo.py                 # 全部 3 个场景
    python scripts/precompute_demo.py --scenario movie
    python scripts/precompute_demo.py --force         # 忽略缓存重新生成
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cleaning import clean_reviews, load_demo_reviews  # noqa: E402
from config import DEMO_DIR, load_scenario_config, taxonomy_tag_names  # noqa: E402
from pipeline import run_analysis  # noqa: E402
from storage import Storage  # noqa: E402


def result_path(scenario_key: str) -> Path:
    return DEMO_DIR / f"{scenario_key}_result.json"


def precompute(scenario_key: str, *, force: bool = False, storage: Storage | None = None) -> dict:
    cfg = load_scenario_config()["scenarios"][scenario_key]
    mapping = load_scenario_config()["demo_field_mapping"]
    raw = load_demo_reviews(scenario_key)
    clean_df, clean_report = clean_reviews(raw, mapping)

    payload = run_analysis(
        clean_df,
        scenario_key,
        storage=storage or Storage(),
        params={"sentiment_mode": "three", "top_n": 10},
        use_cache=not force,
        source="demo",
    )
    payload["meta"]["precomputed"] = True
    payload["meta"]["clean_report"] = {
        k: clean_report[k]
        for k in ("raw_rows", "kept", "dropped_empty", "dropped_too_short", "dropped_duplicate",
                  "has_date", "date_min", "date_max", "bad_ratings")
    }

    out = result_path(scenario_key)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="生成示例数据预计算结果")
    parser.add_argument("--scenario", choices=["movie", "ecommerce", "app"], default=None)
    parser.add_argument("--force", action="store_true", help="忽略 LLM 缓存重新生成")
    args = parser.parse_args()

    keys = [args.scenario] if args.scenario else list(load_scenario_config()["scenarios"].keys())
    storage = Storage()
    for key in keys:
        t0 = time.perf_counter()
        payload = precompute(key, force=args.force, storage=storage)
        meta = payload["meta"]
        senti = {"positive": 0, "neutral": 0, "negative": 0}
        for r in payload["reviews"]:
            senti[r["overall_sentiment"]] = senti.get(r["overall_sentiment"], 0) + 1
        print(
            f"[{key}] mode={meta['mode']} model={meta['model']} "
            f"valid={meta['n_valid']}/{meta['n_raw']} skipped={meta['n_skipped']} "
            f"aspects={meta['n_aspects']} cache_hits={meta['n_cache_hits']} "
            f"duration={meta['duration_s']}s wall={time.perf_counter() - t0:.2f}s "
            f"sentiment={senti} -> {result_path(key).relative_to(ROOT)}"
        )
        tags = taxonomy_tag_names(key)
        bad = [a["aspect"] for a in payload["aspects"] if a["aspect"] not in tags]
        evid_bad = [
            a for a in payload["aspects"] if not a["evidence"] or a["evidence"] not in next(
                r["content"] for r in payload["reviews"] if r["review_id"] == a["review_id"]
            )
        ]
        assert not bad, f"出现枚举外标签: {bad[:5]}"
        assert not evid_bad, f"存在非原文证据: {evid_bad[:2]}"


if __name__ == "__main__":
    main()
