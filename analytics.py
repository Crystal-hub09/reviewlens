"""指标聚合（纯 pandas/标准库的确定性计算，不调用任何 LLM）。

输入：pipeline.run_analysis 产出的 payload（meta / reviews / aspects / failed）。
输出：看板、质检、行动中心与导出所需的全部统计结果。

口径与 PRD §7 完全一致：
- 有效评论数 N = 成功抽取的评论数；好评率 = 正向 / N（二分类：好评 = 正向 + 中性）。
- 主题提及数 = 提及该主题的去重评论数；负面条数 = 其中 sentiment=negative 的条数。
- 负面提及率 = 负面条数 / 主题提及数。
- 环比 = 后 50% 时段 vs 前 50% 时段（按时间排序，两段各 ≥ 30 条才计算）。
- 异常检测 = 按日负面率；基线为 [当日-28 天, 当日-7 天] 区间的日均值/标准差；
  z ≥ 2 且绝对升幅 ≥ 10pp 且当日样本 ≥ 5；数据跨度 < 14 天则跳过。
- priority_score = 负面最高紧急度权重(高100/中50/低10) + min(负面条数,10)×4 + 负面提及率×20。
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from config import ROOT, load_scenario_config, load_taxonomy

URGENCY_WEIGHT = {"high": 100, "medium": 50, "low": 10}
URGENCY_RANK = {"high": 3, "medium": 2, "low": 1}
MANUAL_SECONDS_PER_REVIEW = 30
QOQ_MIN_PER_HALF = 30
ANOMALY_MIN_SAMPLE = 5
ANOMALY_MIN_SPAN_DAYS = 14
ANOMALY_MIN_BASELINE_DAYS = 3
LOW_CONFIDENCE_THRESHOLD = 0.6


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def norm_sentiment_mode(mode: str | None) -> str:
    """把界面文案/英文 key 统一成 'three' 或 'two'。"""
    text = str(mode or "three")
    if text in ("two", "二分类") or "二分类" in text:
        return "two"
    return "three"


def load_demo_result(scenario_key: str) -> dict | None:
    """读取预计算示例结果；不存在或损坏时返回 None。"""
    try:
        rel = load_scenario_config()["scenarios"][scenario_key]["demo_result"]
        path = Path(ROOT) / rel
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _group_map(scenario_key: str) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        groups = load_taxonomy()["scenarios"][scenario_key]["groups"]
        for g in groups:
            for t in g["tags"]:
                out[t["name"]] = g["group"]
    except Exception:
        pass
    return out


def _pct(numerator: float, denominator: float) -> float:
    return round(numerator / denominator * 100, 1) if denominator else 0.0


def _is_good(sentiment: str, mode: str) -> bool:
    """好评判定：三分类只看正向；二分类 = 正向 + 中性。"""
    if mode == "two":
        return sentiment in ("positive", "neutral")
    return sentiment == "positive"


def _priority_score(mentions: int, negative: int, max_urgency: str | None) -> int:
    weight = URGENCY_WEIGHT.get(max_urgency or "low", 0) if negative > 0 else 0
    neg_rate = negative / mentions if mentions else 0.0
    raw = weight + min(negative, 10) * 4 + neg_rate * 20
    return int(round(raw))


def _compose_summary(mentions: int, pos: int, neg: int, pos_ev: list[str], neg_ev: list[str]) -> str:
    """主题摘要（离线兜底 / 无 LLM 时）：由最高频原文证据拼出一句话。"""
    pos_top = Counter([e for e in pos_ev if e]).most_common(1)
    neg_top = Counter([e for e in neg_ev if e]).most_common(1)
    p_quote = pos_top[0][0] if pos_top else ""
    n_quote = neg_top[0][0] if neg_top else ""
    if pos >= neg and pos > 0 and p_quote:
        text = f"好评为主：『{p_quote}』"
        if neg > 0:
            text += f"，另有 {neg} 条吐槽"
    elif neg > 0 and n_quote:
        text = f"吐槽集中：『{n_quote}』"
    elif p_quote:
        text = f"评价正面：『{p_quote}』"
    else:
        text = "评价以中性陈述为主"
    if mentions != pos + neg and pos + neg > 0:
        text += f"（共 {mentions} 条提及）"
    return text if len(text) <= 56 else text[:55] + "…"


def _quantiles(values: list[float]) -> list[float]:
    if not values:
        return [0.0, 0.0]
    lo, hi = min(values), max(values)
    return [round(lo, 2), round(hi, 2)]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def analyze(payload: dict, *, sentiment_mode: str = "three", top_n: int = 10) -> dict:
    """把抽取 payload 聚合成完整看板数据。任何缺失字段都不抛异常。"""
    meta = payload.get("meta", {}) or {}
    reviews = payload.get("reviews", []) or []
    aspects = payload.get("aspects", []) or []
    failed = payload.get("failed", []) or []
    mode = norm_sentiment_mode(sentiment_mode)
    top_n = max(1, int(top_n or 10))

    n_valid = len(reviews)
    scenario_key = str(meta.get("scenario", "movie"))
    group_map = _group_map(scenario_key)

    # ---- 评论级索引 ----
    review_by_id: dict[str, dict] = {}
    for r in reviews:
        review_by_id[str(r.get("review_id", ""))] = r

    # ---- 1) 情感分布 ----
    sent_counts = Counter(str(r.get("overall_sentiment", "neutral")) for r in reviews)
    pos_n = sent_counts.get("positive", 0)
    neu_n = sent_counts.get("neutral", 0)
    neg_n = sent_counts.get("negative", 0)
    good_n = pos_n + neu_n if mode == "two" else pos_n
    good_rate = _pct(good_n, n_valid)
    bad_rate = _pct(n_valid - good_n, n_valid)

    if mode == "two":
        sentiment = {
            "labels": ["好评", "差评"],
            "keys": ["good", "bad"],
            "counts": [good_n, n_valid - good_n],
            "pcts": [_pct(good_n, n_valid), _pct(n_valid - good_n, n_valid)],
            "colors": ["#2E7D32", "#C62828"],
        }
    else:
        sentiment = {
            "labels": ["正向", "中性", "负向"],
            "keys": ["positive", "neutral", "negative"],
            "counts": [pos_n, neu_n, neg_n],
            "pcts": [_pct(pos_n, n_valid), _pct(neu_n, n_valid), _pct(neg_n, n_valid)],
            "colors": ["#2E7D32", "#8A8F98", "#C62828"],
        }

    # ---- 2) 主题 / 痛点统计（按去重评论计数） ----
    theme_mentions: dict[str, set[str]] = defaultdict(set)
    theme_sent: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    theme_urgency: dict[str, list[str]] = defaultdict(list)
    theme_evidence: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    theme_conf: dict[str, list[float]] = defaultdict(list)

    for a in aspects:
        rid = str(a.get("review_id", ""))
        if rid not in review_by_id:
            continue  # 理论不会出现：忽略孤儿方面
        tag = str(a.get("aspect", "")).strip()
        if not tag:
            continue
        senti = str(a.get("sentiment", "neutral"))
        if senti not in ("positive", "neutral", "negative"):
            senti = "neutral"
        theme_mentions[tag].add(rid)
        theme_sent[tag][senti].add(rid)
        ev = str(a.get("evidence", "")).strip()
        if ev:
            theme_evidence[tag][senti].append(ev)
        try:
            theme_conf[tag].append(float(a.get("confidence", 0.5)))
        except (TypeError, ValueError):
            pass
        if senti == "negative":
            theme_urgency[tag].append(str(a.get("urgency", "low")))

    themes: list[dict] = []
    for tag, rids in theme_mentions.items():
        mentions = len(rids)
        p = len(theme_sent[tag]["positive"])
        z = len(theme_sent[tag]["neutral"])
        n = len(theme_sent[tag]["negative"])
        urgs = theme_urgency.get(tag, [])
        top_urgency = max(urgs, key=lambda u: URGENCY_RANK.get(u, 0)) if urgs else None
        themes.append(
            {
                "topic": tag,
                "group": group_map.get(tag, "其他"),
                "mentions": mentions,
                "positive": p,
                "neutral": z,
                "negative": n,
                "neg_rate": _pct(n, mentions),
                "pos_rate": _pct(p, mentions),
                "top_urgency": top_urgency or "",
                "priority_score": _priority_score(mentions, n, top_urgency),
                "avg_confidence": round(statistics.fmean(theme_conf[tag]), 2) if theme_conf[tag] else 0.0,
                "summary": _compose_summary(
                    mentions, p, n, theme_evidence[tag]["positive"], theme_evidence[tag]["negative"]
                ),
                "mentions_ids": sorted(rids),
            }
        )

    themes.sort(key=lambda t: (-t["mentions"], -t["negative"], t["topic"]))
    themes_top = themes[:top_n]
    pains = sorted([t for t in themes if t["negative"] > 0], key=lambda t: (-t["negative"], -t["neg_rate"], t["topic"]))
    pains_top = pains[:8]

    # ---- 3) 趋势与异常 ----
    daily_total: Counter[str] = Counter()
    daily_sent: dict[str, Counter[str]] = defaultdict(Counter)
    for r in reviews:
        d = str(r.get("date", "") or "").strip()
        if not d:
            continue
        daily_total[d] += 1
        daily_sent[d][str(r.get("overall_sentiment", "neutral"))] += 1

    trend_days: list[dict] = []
    sorted_days = sorted(daily_total.keys())
    rates_so_far: list[float] = []
    for d in sorted_days:
        total_d = daily_total[d]
        neg_d = daily_sent[d]["negative"]
        pos_d = daily_sent[d]["positive"]
        neu_d = daily_sent[d]["neutral"]
        rate = round(neg_d / total_d * 100, 1) if total_d else 0.0
        rates_so_far.append(rate)
        window = rates_so_far[-7:]
        trend_days.append(
            {
                "date": d,
                "total": total_d,
                "positive": pos_d,
                "neutral": neu_d,
                "negative": neg_d,
                "neg_rate": rate,
                "neg_rate_7d": round(statistics.fmean(window), 1) if window else 0.0,
                "is_anomaly": False,
                "z": 0.0,
                "baseline": 0.0,
            }
        )

    anomalies = _mark_anomalies(trend_days)
    has_date = len(sorted_days) > 0
    trend = {
        "available": has_date,
        "reason": "" if has_date else "数据中没有可用的评论时间字段",
        "span_days": _span_days(sorted_days),
        "days": trend_days,
        "anomalies": anomalies,
        "anomaly_note": _anomaly_note(sorted_days, anomalies),
    }

    # ---- 4) KPI 卡 ----
    top_theme = themes_top[0] if themes_top else None
    top_pain = pains_top[0] if pains_top else None
    efficiency = _efficiency(meta, n_valid)

    kpis = {
        "n_raw": int(meta.get("n_raw", n_valid)),
        "n_valid": n_valid,
        "n_skipped": len(failed) or int(meta.get("n_skipped", 0)),
        "n_dropped_clean": int(meta.get("n_dropped_clean", 0)),
        "good_rate": good_rate,
        "good_count": good_n,
        "bad_rate": bad_rate,
        "bad_count": n_valid - good_n,
        "positive": pos_n,
        "neutral": neu_n,
        "negative": neg_n,
        "top_theme": top_theme,
        "top_pain": top_pain,
        "efficiency": efficiency,
        "mode": mode,
        "mode_label": "二分类（好评 / 差评）" if mode == "two" else "三分类（正向 / 中性 / 负向）",
    }

    qoq = _qoq(reviews, mode)

    low_conf = sum(1 for r in reviews if _safe_float(r.get("confidence"), 1.0) < LOW_CONFIDENCE_THRESHOLD)
    quality = {
        "n_valid": n_valid,
        "n_skipped": len(failed),
        "skip_rate": _pct(len(failed), n_valid + len(failed)),
        "low_conf_count": low_conf,
        "low_conf_rate": _pct(low_conf, n_valid),
        "avg_confidence": round(
            statistics.fmean([_safe_float(r.get("confidence"), 0.0) for r in reviews]), 2
        )
        if reviews
        else 0.0,
        "n_aspects": len(aspects),
        "avg_aspects_per_review": round(len(aspects) / n_valid, 2) if n_valid else 0.0,
    }

    return {
        "meta": meta,
        "params": {"sentiment_mode": mode, "top_n": top_n},
        "kpis": kpis,
        "sentiment": sentiment,
        "themes": themes,
        "themes_top": themes_top,
        "pains": pains,
        "pains_top": pains_top,
        "trend": trend,
        "qoq": qoq,
        "quality": quality,
        "failed": failed,
        "group_map": group_map,
    }


# ---------------------------------------------------------------------------
# 内部计算
# ---------------------------------------------------------------------------
def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        num = float(value)
        return num if num == num else default
    except (TypeError, ValueError):
        return default


def _span_days(sorted_days: list[str]) -> int:
    if len(sorted_days) < 2:
        return len(sorted_days)
    try:
        d0 = date.fromisoformat(sorted_days[0])
        d1 = date.fromisoformat(sorted_days[-1])
        return (d1 - d0).days + 1
    except ValueError:
        return len(sorted_days)


def _mark_anomalies(trend_days: list[dict]) -> list[dict]:
    """按 PRD §7 标注异常日；就地更新 trend_days 的 is_anomaly/z/baseline。"""
    if len(trend_days) < 2:
        return []
    try:
        dates = [date.fromisoformat(d["date"]) for d in trend_days]
    except ValueError:
        return []
    span = (dates[-1] - dates[0]).days + 1
    if span < ANOMALY_MIN_SPAN_DAYS:
        return []

    anomalies: list[dict] = []
    for i, day in enumerate(trend_days):
        if day["total"] < ANOMALY_MIN_SAMPLE:
            continue
        baseline_rates: list[float] = []
        for j in range(i):
            delta = (dates[i] - dates[j]).days
            if 7 <= delta <= 28:
                baseline_rates.append(float(trend_days[j]["neg_rate"]))
        if len(baseline_rates) < ANOMALY_MIN_BASELINE_DAYS:
            continue
        mean = statistics.fmean(baseline_rates)
        std = statistics.pstdev(baseline_rates)
        current = float(day["neg_rate"])
        z = 99.0 if std == 0 and current > mean else (0.0 if std == 0 else (current - mean) / std)
        rise = current - mean
        day["baseline"] = round(mean, 1)
        day["z"] = round(z, 2)
        if z >= 2 and rise >= 10:
            day["is_anomaly"] = True
            anomalies.append(
                {
                    "date": day["date"],
                    "neg_rate": round(current, 1),
                    "baseline": round(mean, 1),
                    "rise_pp": round(rise, 1),
                    "z": round(z, 2),
                    "total": day["total"],
                    "negative": day["negative"],
                }
            )
    return anomalies


def _anomaly_note(sorted_days: list[str], anomalies: list[dict]) -> str:
    if not sorted_days:
        return "无时间字段，未做异常检测"
    span = _span_days(sorted_days)
    if span < ANOMALY_MIN_SPAN_DAYS:
        return f"时间跨度 {span} 天（不足 {ANOMALY_MIN_SPAN_DAYS} 天），异常检测已跳过"
    if not anomalies:
        return "未检测到显著异常"
    return "；".join(
        f"{a['date']} 负面率 {a['neg_rate']}%（基线 {a['baseline']}%，+{a['rise_pp']}pp，z={a['z']}，n={a['total']}）"
        for a in anomalies
    )


def _efficiency(meta: dict, n_valid: int) -> dict:
    """提效对比：人工预估 = N × 30 秒；提效倍数 = 人工 / 实际耗时。"""
    actual = max(0.01, _safe_float(meta.get("duration_s"), 0.0) or 0.0)
    manual = n_valid * MANUAL_SECONDS_PER_REVIEW
    multiple = manual / actual if actual > 0 else 0.0
    return {
        "n": n_valid,
        "manual_seconds": manual,
        "actual_seconds": round(actual, 2),
        "multiple": round(multiple, 1),
        "mode": str(meta.get("mode", "rule")),
        "per_review_seconds": MANUAL_SECONDS_PER_REVIEW,
    }


def _qoq(reviews: list[dict], mode: str) -> dict:
    """环比：按时间排序后切前后两半，各 ≥ 30 条才计算。"""
    dated = [r for r in reviews if str(r.get("date", "") or "").strip()]
    if len(dated) < QOQ_MIN_PER_HALF * 2:
        return {
            "available": False,
            "reason": f"有效评论不足 {QOQ_MIN_PER_HALF * 2} 条（当前 {len(dated)} 条），不计算环比",
        }
    dated.sort(key=lambda r: str(r["date"]))
    half = len(dated) // 2
    before, after = dated[:half], dated[half:]
    if len(before) < QOQ_MIN_PER_HALF or len(after) < QOQ_MIN_PER_HALF:
        return {
            "available": False,
            "reason": f"前后两段各需 ≥ {QOQ_MIN_PER_HALF} 条有效评论，当前 {len(before)} / {len(after)} 条",
        }

    def neg_rate(rows: list[dict]) -> float:
        return sum(1 for r in rows if r.get("overall_sentiment") == "negative") / len(rows) * 100

    def good_rate(rows: list[dict]) -> float:
        return sum(1 for r in rows if _is_good(str(r.get("overall_sentiment")), mode)) / len(rows) * 100

    neg_b, neg_a = neg_rate(before), neg_rate(after)
    good_b, good_a = good_rate(before), good_rate(after)
    return {
        "available": True,
        "reason": "",
        "split_date": str(before[-1].get("date", "")),
        "n_before": len(before),
        "n_after": len(after),
        "neg_before": round(neg_b, 1),
        "neg_after": round(neg_a, 1),
        "neg_delta_pp": round(neg_a - neg_b, 1),
        "good_before": round(good_b, 1),
        "good_after": round(good_a, 1),
        "good_delta_pp": round(good_a - good_b, 1),
    }


def theme_reviews(analysis: dict, topic: str) -> list[dict]:
    """返回提及某主题的评论 ID 列表（用于下钻联动）。"""
    for t in analysis.get("themes", []):
        if t["topic"] == topic:
            return list(t.get("mentions_ids", []))
    return []


def format_seconds(seconds: float) -> str:
    """把秒格式化为中文可读时长。"""
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return f"{seconds:.2f} 秒" if seconds < 10 else f"{seconds:.1f} 秒"
    minutes, sec = divmod(int(round(seconds)), 60)
    if minutes < 60:
        return f"{minutes} 分 {sec} 秒"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 小时 {minutes} 分"
