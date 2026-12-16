"""人工校准：把人工修正后的情感 / 主题叠加到 AI 抽取结果上，并导出反馈样本。

职责边界：
- 只做确定性数据变换，不调用 LLM；
- 原始 AI 结果（base payload）不被修改，校准结果作为覆盖层参与后续统计；
- 空 topic 列表表示「人工判定为无明确主题」，未出现在校准记录里的评论保持 AI 结果。
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

VALID_SENTIMENTS = ("positive", "neutral", "negative")


def _topics_of(aspects: list[dict]) -> list[str]:
    out: list[str] = []
    for a in aspects:
        tag = str(a.get("aspect", "")).strip()
        if tag and tag not in out:
            out.append(tag)
    return out


def apply_calibrations(payload: dict, calibrations: dict[str, dict]) -> dict:
    """返回叠加人工校准后的 payload 副本（reviews / aspects 均不原地修改）。"""
    if not calibrations:
        return payload

    base_reviews = list(payload.get("reviews", []) or [])
    base_aspects = list(payload.get("aspects", []) or [])
    by_review: dict[str, list[dict]] = defaultdict(list)
    for a in base_aspects:
        by_review[str(a.get("review_id", ""))].append(a)

    new_reviews: list[dict] = []
    new_aspects: list[dict] = []
    for r in base_reviews:
        rid = str(r.get("review_id", ""))
        cal = calibrations.get(rid)
        if not cal:
            new_reviews.append(r)
            continue
        review = dict(r)
        ai_sentiment = str(r.get("overall_sentiment", "neutral"))
        cal_sentiment = cal.get("sentiment")
        if cal_sentiment in VALID_SENTIMENTS:
            review["overall_sentiment"] = cal_sentiment
            review["calibrated"] = True
            review["confidence"] = 1.0
        review["_ai_sentiment"] = ai_sentiment
        new_reviews.append(review)

        if "topics" not in cal or cal.get("topics") is None:
            # 只校准情感：保留原有方面级结果
            new_aspects.extend(by_review.get(rid, []))
            continue
        aspect_sentiment = cal_sentiment if cal_sentiment in VALID_SENTIMENTS else ai_sentiment
        seen: set[str] = set()
        for tag in cal.get("topics") or []:
            tag = str(tag).strip()
            if not tag or tag in seen:
                continue
            seen.add(tag)
            new_aspects.append(
                {
                    "review_id": rid,
                    "aspect": tag,
                    "sentiment": aspect_sentiment,
                    "evidence": "",
                    "confidence": 1.0,
                    "urgency": "low",
                    "manual": True,
                }
            )

    # 校准记录里出现、但已不在评论集中的孤儿记录忽略
    out = dict(payload)
    out["reviews"] = new_reviews
    out["aspects"] = new_aspects
    return out


def calibration_samples(base_payload: dict, calibrations: dict[str, dict]) -> list[dict]:
    """生成反馈样本：原文 + AI 原始判定 + 人工判定（可用于 Few-Shot 示例或提示词回归）。"""
    if not calibrations:
        return []
    reviews = {str(r.get("review_id", "")): r for r in base_payload.get("reviews", []) or []}
    by_review: dict[str, list[dict]] = defaultdict(list)
    for a in base_payload.get("aspects", []) or []:
        by_review[str(a.get("review_id", ""))].append(a)
    samples: list[dict] = []
    for rid in sorted(calibrations):
        r = reviews.get(rid)
        if r is None:
            continue
        cal = calibrations[rid]
        ai_sentiment = str(r.get("overall_sentiment", "neutral"))
        human_sentiment = cal.get("sentiment")
        if human_sentiment not in VALID_SENTIMENTS:
            human_sentiment = ai_sentiment
        human_topics = (
            [str(t).strip() for t in cal.get("topics") or [] if str(t).strip()]
            if cal.get("topics") is not None
            else _topics_of(by_review.get(rid, []))
        )
        samples.append(
            {
                "review_id": rid,
                "content": str(r.get("content", "")),
                "date": str(r.get("date", "")),
                "ai": {"sentiment": ai_sentiment, "topics": _topics_of(by_review.get(rid, []))},
                "human": {"sentiment": human_sentiment, "topics": human_topics},
                "updated_at": str(cal.get("updated_at", "")),
            }
        )
    return samples


def calibration_jsonl(base_payload: dict, calibrations: dict[str, dict]) -> bytes:
    """导出 JSONL 字节（每行一条样本，UTF-8）。"""
    lines = [json.dumps(s, ensure_ascii=False) for s in calibration_samples(base_payload, calibrations)]
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")


def diff_summary(calibrations: dict[str, dict]) -> dict[str, Any]:
    """校准概况：条数与情感修正数（用于界面展示）。"""
    total = len(calibrations)
    senti_changed = sum(1 for c in calibrations.values() if c.get("sentiment"))
    return {"total": total, "sentiment_set": senti_changed}
