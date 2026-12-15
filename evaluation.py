"""质量评测：人工标注一致率、混淆矩阵、主题命中率、页面现场抽标。

- 评测集：data/golden_labels.csv（影视短评场景 60 条，字段 review_id / human_sentiment /
  human_aspects（分号分隔）/ annotator_note）。
- evaluate()：把一次分析结果与评测集按 review_id 对齐后计算指标（只统计两边都有的评论）。
- evaluate_live()：现场抽标（st.data_editor 的 20 条）实时计算，未填人工情感的条目不进入分母。
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from config import ROOT, load_scenario_config

SENT_KEYS = ["positive", "neutral", "negative"]
SENT_CN = {"positive": "正向", "neutral": "中性", "negative": "负向"}
CN_TO_KEY = {"正向": "positive", "中性": "neutral", "负向": "negative"}
_ASPECT_SPLIT_RE = re.compile(r"[;；、,，|/]")


def split_aspects(value: object) -> set[str]:
    """把「故事逻辑;节奏」这类人工标注文本切成集合；空值返回空集。"""
    if value is None:
        return set()
    if isinstance(value, float) and pd.isna(value):
        return set()
    text = str(value).strip()
    if not text:
        return set()
    return {p.strip() for p in _ASPECT_SPLIT_RE.split(text) if p.strip()}


def load_golden(scenario_key: str = "movie") -> pd.DataFrame | None:
    """读取当前场景的人工评测集；未配置或文件缺失返回 None。"""
    try:
        rel = load_scenario_config()["scenarios"][scenario_key].get("golden_labels")
        if not rel:
            return None
        path = Path(ROOT) / rel
        if not path.exists():
            return None
        df = pd.read_csv(path, encoding="utf-8-sig")
        if "scenario" in df.columns:
            df = df[df["scenario"].astype(str) == scenario_key]
        if df.empty:
            return None
        return df
    except Exception:
        return None


def _pct(num: float, den: float) -> float:
    return round(num / den * 100, 1) if den else 0.0


def _agreement(rows: list[dict]) -> dict:
    """rows: review_id / human_sentiment / ai_sentiment / human_aspects(set) / ai_aspects(set)。"""
    n = len(rows)
    sent_match = sum(1 for r in rows if r["human_sentiment"] == r["ai_sentiment"])
    exact_match = sum(1 for r in rows if r["human_aspects"] == r["ai_aspects"])
    hit_den = sum(len(r["human_aspects"]) for r in rows)
    hit_num = sum(len(r["human_aspects"] & r["ai_aspects"]) for r in rows)

    idx = {k: i for i, k in enumerate(SENT_KEYS)}
    confusion = [[0 for _ in SENT_KEYS] for _ in SENT_KEYS]
    for r in rows:
        hi, ai = idx.get(r["human_sentiment"]), idx.get(r["ai_sentiment"])
        if hi is not None and ai is not None:
            confusion[hi][ai] += 1

    return {
        "n": n,
        "sentiment_match": sent_match,
        "sentiment_agreement": _pct(sent_match, n),
        "aspect_exact_match": exact_match,
        "aspect_exact_agreement": _pct(exact_match, n),
        "aspect_hit_rate": _pct(hit_num, hit_den) if hit_den else None,
        "confusion": confusion,
        "labels": SENT_KEYS,
        "labels_cn": [SENT_CN[k] for k in SENT_KEYS],
    }


def evaluate(payload: dict, golden_df: pd.DataFrame | None) -> dict:
    """用人工评测集评估一次分析结果。"""
    if golden_df is None or golden_df.empty:
        return {"available": False, "reason": "当前场景暂无人工评测集"}

    reviews = {str(r.get("review_id")): r for r in payload.get("reviews", [])}
    ai_aspects: dict[str, set[str]] = {}
    for a in payload.get("aspects", []):
        rid = str(a.get("review_id"))
        ai_aspects.setdefault(rid, set()).add(str(a.get("aspect", "")))

    rows: list[dict] = []
    missing = 0
    for g in golden_df.to_dict("records"):
        rid = str(g.get("review_id", "")).strip()
        human_sent = str(g.get("human_sentiment", "")).strip().lower()
        if rid not in reviews:
            missing += 1
            continue
        if human_sent not in SENT_KEYS:
            missing += 1
            continue
        r = reviews[rid]
        human_aspects = split_aspects(g.get("human_aspects"))
        ai_set = {x for x in ai_aspects.get(rid, set()) if x}
        ai_sent = str(r.get("overall_sentiment", ""))
        rows.append(
            {
                "review_id": rid,
                "content": str(r.get("content", "")),
                "human_sentiment": human_sent,
                "ai_sentiment": ai_sent,
                "human_sentiment_cn": SENT_CN.get(human_sent, human_sent),
                "ai_sentiment_cn": SENT_CN.get(ai_sent, ai_sent),
                "human_aspects": human_aspects,
                "ai_aspects": ai_set,
                "human_aspects_text": "；".join(sorted(human_aspects)),
                "ai_aspects_text": "；".join(sorted(ai_set)),
                "sentiment_match": human_sent == ai_sent,
                "aspect_match": human_aspects == ai_set,
                "note": str(g.get("annotator_note", "") or ""),
            }
        )

    if not rows:
        return {
            "available": False,
            "reason": "评测集评论 ID 与当前分析结果不匹配（评测集仅对应示例数据）",
            "missing": missing,
        }
    result = _agreement(rows)
    result.update(
        {
            "available": True,
            "reason": "",
            "rows": rows,
            "missing": missing,
            "mismatches": [r for r in rows if not r["sentiment_match"]],
        }
    )
    return result


def evaluate_live(sample_rows: list[dict]) -> dict:
    """现场抽标实时计算。sample_rows 每条含 ai_sentiment / ai_aspects(set) /
    human_sentiment(str|None) / human_aspects(set)。未填人工情感的条目不进分母。"""
    labeled: list[dict] = []
    for r in sample_rows:
        human = r.get("human_sentiment")
        if human in SENT_KEYS:
            labeled.append(r)
    base = _agreement(labeled)
    base.update(
        {
            "total": len(sample_rows),
            "labeled": len(labeled),
            "sentiment_mismatches": [r for r in labeled if r["human_sentiment"] != r["ai_sentiment"]],
            "aspect_mismatches": [r for r in labeled if r["human_aspects"] != r["ai_aspects"]],
        }
    )
    return base


def confusion_dataframe(confusion: list[list[int]], labels_cn: list[str]) -> pd.DataFrame:
    """混淆矩阵（行 = 人工，列 = AI）转 DataFrame，便于页面展示与导出。"""
    data = {"人工 \\ AI": labels_cn}
    for j, label in enumerate(labels_cn):
        data[f"AI·{label}"] = [confusion[i][j] for i in range(len(confusion))]
    return pd.DataFrame(data)
