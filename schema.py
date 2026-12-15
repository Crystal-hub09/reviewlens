"""LLM 抽取结果的数据契约（Pydantic v2）与规范化校验。

对外核心函数：normalize_review_result —— 把模型返回的原始 dict 规整为可入库结构，
并返回 issues（被丢弃的非法方面、被降级的证据等），供日志与质量统计使用。

规则（与 PRD §4.3 一致）：
- aspect 必须属于当前场景固定枚举，否则丢弃该方面；
- evidence 必须是清洗后原文的连续子串，否则保留但 confidence = min(confidence, 0.3)；
- 每条评论最多 3 个方面；无明确方面时 aspects 可为空数组。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Sentiment = Literal["positive", "neutral", "negative"]
Urgency = Literal["high", "medium", "low"]

MAX_ASPECTS = 3
MAX_EVIDENCE_CHARS = 60
MAX_SUMMARY_CHARS = 25
LOW_CONFIDENCE_CAP = 0.3


class Aspect(BaseModel):
    model_config = ConfigDict(extra="ignore")

    aspect: str
    sentiment: Sentiment
    evidence: str = ""
    confidence: float = Field(ge=0, le=1)
    urgency: Urgency = "low"


class ReviewAnalysis(BaseModel):
    model_config = ConfigDict(extra="ignore")

    review_id: str
    overall_sentiment: Sentiment
    confidence: float = Field(ge=0, le=1)
    aspects: list[Aspect] = Field(default_factory=list)
    summary: str = ""


class ResultValidationError(ValueError):
    """单条抽取结果不可用（需要走重试 / 跳过）。"""


_SENTIMENT_ALIASES: dict[str, str] = {
    "positive": "positive",
    "正向": "positive",
    "正面": "positive",
    "好评": "positive",
    "积极": "positive",
    "pos": "positive",
    "neutral": "neutral",
    "中性": "neutral",
    "中立": "neutral",
    "一般": "neutral",
    "mixed": "neutral",
    "negative": "negative",
    "负向": "negative",
    "负面": "negative",
    "差评": "negative",
    "消极": "negative",
}

_URGENCY_ALIASES: dict[str, str] = {
    "high": "high",
    "高": "high",
    "紧急": "high",
    "urgent": "high",
    "medium": "medium",
    "中": "medium",
    "normal": "medium",
    "low": "low",
    "低": "low",
}


def map_sentiment(value: Any) -> str | None:
    """把模型可能输出的中英文/大小写情感词映射到三分类枚举。"""
    if value is None:
        return None
    return _SENTIMENT_ALIASES.get(str(value).strip().lower())


def map_urgency(value: Any) -> str | None:
    if value is None:
        return None
    return _URGENCY_ALIASES.get(str(value).strip().lower())


def _to_confidence(value: Any, default: float = 0.5) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return max(0.0, min(1.0, num))


def _clean_text(value: Any, limit: int | None = None) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).replace("\n", " ").replace("\r", " ").split()).strip()
    if limit is not None and len(text) > limit:
        text = text[:limit]
    return text


def _majority_sentiment(sentiments: list[str]) -> str:
    """少数服从多数；平票按 neutral 处理。"""
    if not sentiments:
        return "neutral"
    pos = sentiments.count("positive")
    neg = sentiments.count("negative")
    if pos > neg and pos > len(sentiments) / 2:
        return "positive"
    if neg > pos and neg > len(sentiments) / 2:
        return "negative"
    return "neutral"


def normalize_review_result(
    raw: Any,
    *,
    review_id: str,
    content: str,
    allowed_tags: list[str] | set[str],
    max_aspects: int = MAX_ASPECTS,
) -> tuple[dict, list[str]]:
    """校验并规整单条评论的模型输出；不可用时抛 ResultValidationError。

    返回：(规整后的 dict, issues 列表)。规整后的 dict 字段与 ReviewAnalysis 一致。
    """
    if not isinstance(raw, dict):
        raise ResultValidationError("返回项不是 JSON 对象")

    issues: list[str] = []
    allowed = {str(t) for t in allowed_tags}

    # ---- 1) 先解析方面（未知标签丢弃、去重） ----
    raw_aspects = raw.get("aspects")
    if raw_aspects is None:
        raw_aspects = []
    if not isinstance(raw_aspects, list):
        issues.append("aspects 不是数组，已置空")
        raw_aspects = []

    parsed_aspects: list[dict] = []
    seen: set[str] = set()
    for item in raw_aspects:
        if not isinstance(item, dict):
            issues.append("忽略非对象的方面项")
            continue
        name = _clean_text(item.get("aspect"))
        if not name:
            continue
        if name not in allowed:
            issues.append(f"丢弃未知标签「{name[:20]}」")
            continue
        if name in seen:
            continue
        seen.add(name)
        parsed_aspects.append(item)

    # ---- 2) 整体情感：缺失/非法时用方面多数票兜底 ----
    overall = map_sentiment(raw.get("overall_sentiment"))
    if overall is None:
        if parsed_aspects:
            overall = _majority_sentiment(
                [map_sentiment(a.get("sentiment")) or "neutral" for a in parsed_aspects]
            )
            issues.append("overall_sentiment 非法，已按方面多数票推断")
        else:
            raise ResultValidationError("overall_sentiment 缺失或非法")

    overall_conf = _to_confidence(raw.get("confidence"), default=0.5)

    # ---- 3) 逐项规整方面 ----
    aspects: list[dict] = []
    for item in parsed_aspects[: max(1, int(max_aspects))]:
        name = _clean_text(item.get("aspect"))
        sentiment = map_sentiment(item.get("sentiment")) or overall
        conf = _to_confidence(item.get("confidence"), default=overall_conf)
        evidence = _clean_text(item.get("evidence"), limit=MAX_EVIDENCE_CHARS)
        if not evidence or evidence not in content:
            # 证据必须能在原文里逐字找到；找不到就降置信度，绝不丢弃原文依据
            issues.append(f"方面「{name}」的 evidence 不是原文子串，已降置信度")
            conf = min(conf, LOW_CONFIDENCE_CAP)
            evidence = _clean_text(item.get("evidence"), limit=MAX_EVIDENCE_CHARS)
        urgency = map_urgency(item.get("urgency")) or (
            "medium" if sentiment == "negative" else "low"
        )
        aspects.append(
            {
                "aspect": name,
                "sentiment": sentiment,
                "evidence": evidence,
                "confidence": round(conf, 3),
                "urgency": urgency,
            }
        )
    if len(parsed_aspects) > max_aspects:
        issues.append(f"方面超过 {max_aspects} 个，已截断")

    # ---- 4) 摘要 ----
    summary = _clean_text(raw.get("summary"))
    if not summary:
        summary = content[:MAX_SUMMARY_CHARS]
    if len(summary) > MAX_SUMMARY_CHARS:
        summary = summary[: MAX_SUMMARY_CHARS - 1] + "…"

    model = ReviewAnalysis(
        review_id=str(review_id),
        overall_sentiment=overall,
        confidence=round(overall_conf, 3),
        aspects=[Aspect(**a) for a in aspects],
        summary=summary,
    )
    return model.model_dump(), issues
