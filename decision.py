"""业务决策层：把统计结果翻译成业务优先级与可执行洞察（纯函数，不依赖 Streamlit）。

1. 痛点业务分级：阻断型 > 体验型 > 建议型，排序不再只看负面条数；
2. 顶部「智能舆情洞察摘要」：3–5 条业务结论（现状 / 时段对比 / 风险 / 亮点 / 建议）；
3. 主题详情抽屉数据：给定主题的情感分布、典型原声与建议动作。

口径约定：
- 业务分级按场景固定标签映射（``TIER_BY_SCENARIO``），未收录主题再按关键词兜底；
- 同一分级内排序沿用 analytics 产出的 ``priority_score``（紧急度 + 负面条数 + 负面率）；
- 所有文案里的数字都来自传入的 analysis / payload，不编造。
"""

from __future__ import annotations

from typing import Any

TIER_ORDER: tuple[str, ...] = ("阻断型", "体验型", "建议型")
TIER_RANK: dict[str, int] = {tier: len(TIER_ORDER) - i for i, tier in enumerate(TIER_ORDER)}
TIER_LEVEL: dict[str, str] = {"阻断型": "高", "体验型": "中", "建议型": "低"}

# 场景标签 → 业务分级（与 config/taxonomy.json 标签一一对应；新增标签时在此补充）
TIER_BY_SCENARIO: dict[str, dict[str, str]] = {
    "movie": {
        # 影视场景：剧情逻辑崩坏属「劝退级」核心问题（阻断型），优先于单纯高频吐槽
        "阻断型": ["故事逻辑"],
        "体验型": [
            "节奏", "结局", "演员演技", "角色选角", "台词",
            "画面特效", "配乐音效", "情绪共鸣", "观影爽感", "氛围紧张", "服化道美术",
        ],
        "建议型": ["改编还原", "营销预期", "票价排片"],
    },
    "ecommerce": {
        "阻断型": ["功能性能", "包装破损", "退换货"],
        "体验型": [
            "质量做工", "外观颜值", "尺寸规格", "使用效果", "发货速度",
            "配送服务", "优惠活动", "客服售后", "商家态度", "商品包装",
        ],
        "建议型": ["价格性价比"],
    },
    "app": {
        "阻断型": ["稳定性闪退", "登录注册", "会员付费", "扣费退款"],
        "体验型": [
            "性能卡顿", "操作交互", "广告体验", "客服反馈", "隐私权限",
            "界面设计", "内容质量", "版本更新",
        ],
        "建议型": ["功能缺失", "内容更新"],
    },
}

# 未收录主题的关键词兜底（按顺序匹配，阻断优先）
_TIER_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("闪退", "崩溃", "登录", "注册", "支付", "扣费", "退款", "账号", "无法使用", "失效", "数据丢失", "阻断"), "阻断型"),
    (("建议", "新增", "更新", "内容诉求", "改编", "营销", "票价", "排片", "定价", "优惠"), "建议型"),
)


def classify_business_tier(scenario_key: str | None, topic: str, group: str = "") -> str:
    """返回主题的业务分级：阻断型 / 体验型 / 建议型。"""
    topic = str(topic or "").strip()
    mapping = TIER_BY_SCENARIO.get(str(scenario_key or ""), {})
    for tier in TIER_ORDER:
        if topic in mapping.get(tier, []):
            return tier
    for keywords, tier in _TIER_KEYWORDS:
        if any(k in topic for k in keywords):
            return tier
    # 说明：未命中固定配置时默认「体验型」，比直接按提及量排序更稳妥
    return "体验型"


def _quotes(payload: dict, topic: str, sentiment: str, limit: int) -> list[dict]:
    from insights import quotes_for_topic  # 延迟导入，避免模块循环

    return quotes_for_topic(payload, topic, sentiment, limit)


def _action(topic: str, group: str, negative: int, neg_rate: float) -> str:
    from insights import suggest_action

    return suggest_action(topic, group, negative, neg_rate)


def prioritize_pains(
    analysis: dict,
    payload: dict | None,
    scenario_key: str | None = None,
    *,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """把负面痛点按「业务分级 + 优先级分」排序，并附带原声与建议动作。"""
    scenario = scenario_key or str(analysis.get("meta", {}).get("scenario", "movie"))
    payload = payload or {}
    items: list[dict[str, Any]] = []
    for theme in analysis.get("pains", []) or []:
        topic = str(theme.get("topic", ""))
        tier = classify_business_tier(scenario, topic, str(theme.get("group", "")))
        quotes = _quotes(payload, topic, "negative", 2)
        items.append(
            {
                "topic": topic,
                "group": str(theme.get("group", "")),
                "tier": tier,
                "tier_rank": TIER_RANK.get(tier, 0),
                "level": TIER_LEVEL.get(tier, "中"),
                "mentions": int(theme.get("mentions", 0)),
                "negative": int(theme.get("negative", 0)),
                "neg_rate": float(theme.get("neg_rate", 0.0)),
                "priority_score": int(theme.get("priority_score", 0)),
                "top_urgency": str(theme.get("top_urgency", "") or ""),
                "summary": str(theme.get("summary", "")),
                "quotes": quotes[:2],
                "action": _action(topic, str(theme.get("group", "")), int(theme.get("negative", 0)), float(theme.get("neg_rate", 0.0))),
            }
        )
    items.sort(key=lambda x: (-x["tier_rank"], -x["priority_score"], -x["negative"], -x["neg_rate"], x["topic"]))
    for idx, item in enumerate(items, start=1):
        item["rank"] = idx
    return items[: max(0, int(limit))]


def _brief_theme_quote(payload: dict, topic: str, sentiment: str) -> str:
    quotes = _quotes(payload, topic, sentiment, 1)
    return str(quotes[0].get("quote", "")) if quotes else ""


def build_rule_insight_brief(
    analysis: dict,
    payload: dict | None,
    scenario_key: str | None = None,
    *,
    comparison: dict | None = None,
    scope_label: str = "全部评论",
    max_bullets: int = 5,
) -> dict[str, Any]:
    """规则引擎生成 3–5 条业务洞察摘要 + 风险告警（无 LLM Key 时的确定输出）。"""
    payload = payload or {}
    scenario = scenario_key or str(analysis.get("meta", {}).get("scenario", "movie"))
    k = analysis.get("kpis", {}) or {}
    n_valid = int(k.get("n_valid", 0) or 0)
    if n_valid <= 0:
        return {
            "scope": scope_label,
            "source": "rule",
            "alert": None,
            "bullets": [
                {"tag": "数据提示", "tone": "info", "title": "当前范围内暂无可分析评论", "text": "调整筛选条件或先完成一次评论分析。"}
            ],
        }

    good_rate = float(k.get("good_rate", 0.0) or 0.0)
    # 负面占比从 sentiment 分布取值，避免与主题负面提及率混淆
    senti = analysis.get("sentiment", {}) or {}
    counts = senti.get("counts", []) or []
    pcts = senti.get("pcts", []) or []
    if len(counts) >= 2:
        neg_rate = round(float(pcts[1] if str(k.get("mode", "three")) == "two" else pcts[min(2, len(pcts) - 1)]), 1)
    else:
        neg_rate = round(100.0 - good_rate, 1)

    trends = analysis.get("trend", {}) or {}
    anomalies = list(trends.get("anomalies", []) or [])
    q = analysis.get("qoq", {}) or {}
    cmp_ok = bool(comparison and comparison.get("available"))
    top_pains = prioritize_pains(analysis, payload, scenario, limit=5)

    # ---- 风险告警条：异常日优先，其次周期对比走弱 ----
    alert: dict[str, str] | None = None
    if anomalies:
        a = max(anomalies, key=lambda x: (float(x.get("z", 0) or 0), float(x.get("rise_pp", 0) or 0)))
        alert = {
            "level": "risk",
            "title": f"{a.get('date', '')} 负面率异常升高",
            "text": (
                f"当日负面率 {a.get('neg_rate', 0)}%（基线 {a.get('baseline', 0)}%，"
                f"上升 {a.get('rise_pp', 0)}pp，样本 {a.get('total', 0)} 条，z={a.get('z', 0)}）。"
            ),
        }
    elif cmp_ok and str(comparison.get("verdict", "")) == "走弱":
        alert = {
            "level": "risk",
            "title": "当前期口碑走弱",
            "text": (
                f"好评率 {comparison['base']['good_rate']}% → {comparison['current']['good_rate']}%"
                f"（{float(comparison.get('delta_good_pp', 0.0)):+.1f}pp），"
                f"负面率 {comparison['base']['neg_rate']}% → {comparison['current']['neg_rate']}%"
                f"（{float(comparison.get('delta_neg_pp', 0.0)):+.1f}pp）。"
            ),
        }

    bullets: list[dict[str, str]] = []

    # 1) 口碑现状
    basis = ""
    if q.get("available"):
        basis = f"；后半段好评率较前半段 {float(q.get('good_delta_pp', 0.0)):+.1f}pp"
    bullets.append(
        {
            "tag": "口碑现状",
            "tone": "info",
            "title": f"好评率 {good_rate:.1f}%，负面占比 {neg_rate:.1f}%",
            "text": f"基于 {n_valid} 条有效评论（原始 {int(k.get('n_raw', n_valid))} 条，失败跳过 {int(k.get('n_skipped', 0))} 条）{basis}。",
        }
    )

    # 2) 时段对比（有数据时才输出）
    if cmp_ok:
        verdict = str(comparison.get("verdict", "基本持平"))
        tone = "good" if verdict == "改善" else ("risk" if verdict == "走弱" else "info")
        bullets.append(
            {
                "tag": "时段对比",
                "tone": tone,
                "title": f"当前期 vs 基准期：口碑{verdict}",
                "text": (
                    f"当前期好评率 {comparison['current']['good_rate']}% / 负面率 {comparison['current']['neg_rate']}%，"
                    f"基准期 {comparison['base']['good_rate']}% / {comparison['base']['neg_rate']}%，"
                    f"分别变化 {float(comparison.get('delta_good_pp', 0.0)):+.1f}pp / {float(comparison.get('delta_neg_pp', 0.0)):+.1f}pp。"
                ),
            }
        )

    # 3) 最高风险问题（按业务优先级而不是单纯提及量）
    if top_pains:
        top = top_pains[0]
        quote = str((top["quotes"][0] if top["quotes"] else {}).get("quote", "")).strip()
        q_text = f"用户原声：『{quote[:40]}{'…' if len(quote) > 40 else ''}』" if quote else "暂无原文摘录。"
        bullets.append(
            {
                "tag": "最高风险",
                "tone": "risk",
                "title": f"{top['tier']} · {top['topic']}（负面 {top['negative']} 条，负面率 {top['neg_rate']}%）",
                "text": f"业务优先级分 {top['priority_score']}。{q_text}",
            }
        )
    else:
        bullets.append(
            {"tag": "风险扫描", "tone": "good", "title": "未识别到集中负面痛点", "text": "当前范围内负面反馈较分散，建议保持监测。"}
        )

    # 4) 正向亮点
    pos_themes = [t for t in analysis.get("themes", []) or [] if int(t.get("positive", 0) or 0) > 0]
    if pos_themes:
        best = max(pos_themes, key=lambda t: (int(t.get("positive", 0) or 0), float(t.get("pos_rate", 0.0) or 0.0), t["topic"]))
        p_quote = _brief_theme_quote(payload, best["topic"], "positive")
        p_text = f"用户认可：『{p_quote[:40]}{'…' if len(p_quote) > 40 else ''}』" if p_quote else str(best.get("summary", ""))
        bullets.append(
            {
                "tag": "正向亮点",
                "tone": "good",
                "title": f"{best['topic']}（正向 {best['positive']} 条 / 提及 {best['mentions']} 条）",
                "text": p_text,
            }
        )

    # 5) 业务建议（基于最高优先级痛点）
    if top_pains:
        top = top_pains[0]
        extra = ""
        if len(top_pains) > 1:
            second = top_pains[1]
            extra = f" 同时关注{second['tier']}「{second['topic']}」（负面 {second['negative']} 条）。"
        bullets.append(
            {
                "tag": "业务建议",
                "tone": "action",
                "title": f"优先处理「{top['topic']}」（{top['level']}优先级）",
                "text": f"{top['action']}{extra}",
            }
        )
    else:
        bullets.append(
            {"tag": "业务建议", "tone": "action", "title": "沉淀正向口碑素材", "text": "将高频好评点用于详情页与投放素材，并持续监测负面变化。"}
        )

    return {
        "scope": scope_label,
        "source": "rule",
        "alert": alert,
        "bullets": bullets[: max(3, min(5, int(max_bullets)))] if len(bullets) >= 3 else bullets,
    }


def topic_drawer_detail(
    analysis: dict,
    payload: dict | None,
    topic: str,
    scenario_key: str | None = None,
    *,
    limit: int = 3,
) -> dict[str, Any] | None:
    """右侧主题洞察抽屉数据：情感分布 + 核心观点 + 正负典型原声 + 建议动作。"""
    payload = payload or {}
    theme = next((t for t in analysis.get("themes", []) or [] if str(t.get("topic")) == str(topic)), None)
    if theme is None:
        return None
    scenario = scenario_key or str(analysis.get("meta", {}).get("scenario", "movie"))
    tier = classify_business_tier(scenario, str(topic), str(theme.get("group", "")))
    return {
        "topic": str(topic),
        "group": str(theme.get("group", "")),
        "tier": tier,
        "level": TIER_LEVEL.get(tier, "中"),
        "mentions": int(theme.get("mentions", 0)),
        "positive": int(theme.get("positive", 0)),
        "neutral": int(theme.get("neutral", 0)),
        "negative": int(theme.get("negative", 0)),
        "neg_rate": float(theme.get("neg_rate", 0.0)),
        "pos_rate": float(theme.get("pos_rate", 0.0)),
        "priority_score": int(theme.get("priority_score", 0)),
        "summary": str(theme.get("summary", "")),
        "action": _action(str(topic), str(theme.get("group", "")), int(theme.get("negative", 0)), float(theme.get("neg_rate", 0.0))),
        "positive_quotes": _quotes(payload, topic, "positive", limit),
        "negative_quotes": _quotes(payload, topic, "negative", limit),
    }


# ---------------------------------------------------------------------------
# 图表结论句：每张图配一句确定性的「数据事实 + 业务含义」，不依赖 LLM
# ---------------------------------------------------------------------------
def takeaway_sentiment(sentiment: dict) -> str:
    """情感分布图结论句：三类构成带分母 + 一句口径含义。"""
    labels = [str(x) for x in (sentiment.get("labels") or [])]
    counts = list(sentiment.get("counts") or [])
    pcts = list(sentiment.get("pcts") or [])
    if not labels or not counts:
        return ""
    parts = " · ".join(f"{lab} {pct}%（{cnt} 条）" for lab, cnt, pct in zip(labels, counts, pcts))
    if len(labels) >= 3:
        return f"{parts}：中性评论单列，不并入好评，避免好评率虚高"
    return f"{parts}：二分类口径（好评 / 差评）"


def takeaway_themes(themes_top: list[dict], pains: list[dict] | None = None) -> str:
    """主题提及排行图结论句：TOP 主题与负面痛点是否同源。"""
    if not themes_top:
        return ""
    top = themes_top[0]
    text = f"提及最多：{top['topic']}（{int(top['mentions'])} 条）"
    if len(themes_top) > 1:
        second = themes_top[1]
        text += f"，其次 {second['topic']}（{int(second['mentions'])} 条）"
    if pains:
        pain_topic = str(pains[0].get("topic", ""))
        if pain_topic == str(top["topic"]):
            text += f"；高频不等于好评——负面痛点第一也是{pain_topic}"
        else:
            text += f"；高频不等于好评——负面痛点第一是{pain_topic}"
    return text


def takeaway_trend(trend: dict, baseline_rate: float | None = None) -> str:
    """情感趋势图结论句：异常日 / 未检测到显著异常 + 整体基线说明。"""
    if not trend.get("available"):
        return str(trend.get("reason", "") or "趋势图不可用")
    anomalies = list(trend.get("anomalies", []) or [])
    if anomalies:
        a = max(anomalies, key=lambda x: (float(x.get("z", 0) or 0), float(x.get("rise_pp", 0) or 0)))
        text = (
            f"{len(anomalies)} 个异常日，最高 {a.get('date', '')}：负面率 {a.get('neg_rate', 0)}%"
            f"（基线 {a.get('baseline', 0)}%，+{a.get('rise_pp', 0)}pp，n={a.get('total', 0)}）"
        )
    else:
        text = str(trend.get("anomaly_note", "") or "未检测到显著异常")
    if baseline_rate is not None:
        text += f"；虚线 = 整体负面率 {baseline_rate}%"
    return text


def takeaway_pains(pains: list[dict], baseline_rate: float | None = None) -> str:
    """负面痛点图结论句：业务优先级第一 + 分母 + 与整体基线对比。"""
    if not pains:
        return ""
    top = pains[0]
    text = (
        f"业务优先级第一：{top['topic']}（{top.get('tier', '体验型')}）· 负面 {int(top['negative'])} 条 · "
        f"负面提及率 {top['neg_rate']}%（{int(top['negative'])}/{int(top['mentions'])}）· 优先级分 {int(top['priority_score'])}"
    )
    if baseline_rate is not None:
        delta = round(float(top["neg_rate"]) - float(baseline_rate), 1)
        if delta > 0:
            text += f" · 高于整体基线 {baseline_rate}%（+{delta}pp）"
        elif delta < 0:
            text += f" · 低于整体基线 {baseline_rate}%（{delta}pp）"
        else:
            text += f" · 等于整体基线 {baseline_rate}%"
    return text
