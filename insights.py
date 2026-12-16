"""文案生成：高频观点摘要、周报、改进任务清单、痛点评论文案。

原则（PRD §1 / §8）：数字先由 analytics 算好，LLM 只基于给定统计与原文写文案。
- 配置了 LLM 且调用成功：source="llm"，输出经过「数字核验」（不能出现输入里没有的数字）；
- 无 Key / 调用失败 / 核验不通过：回退到确定性模板（source="rule" 或 "rule_fallback"），
  保证无 Key 也能完整演示，且模板不会编造数字。
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Callable

from config import PROMPT_VERSION, get_llm_config, load_scenario_config
from llm_client import LLMClient, LLMError
from prompts import (
    ACTION_TYPES,
    build_action_messages,
    build_insight_messages,
    build_summary_messages,
    build_weekly_report_messages,
)

_NUM_RE = re.compile(r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?)")

STATUS_CN = {"todo": "待处理", "doing": "进行中", "done": "已完成"}
CN_TO_STATUS = {v: k for k, v in STATUS_CN.items()}

# 各分组对应的确定性建议动作（规则模板与任务清单共用）
GROUP_ACTION: dict[str, str] = {
    "剧情": "内容/编剧团队复盘该主题的高频差评原句，列出 2 条可执行的调整项并纳入下阶段制作评审",
    "表演": "复盘选角与表演指导环节，针对差评集中的角色安排专项复盘",
    "制作": "制作团队核查该环节的交付标准，制定可量化的提升清单并复验",
    "体验": "结合差评原句评估观众预期与观影体验管理，优化内容呈现与宣发口径",
    "商品": "抽检在售批次并复核详情页描述，必要时同步供应链整改",
    "物流": "核查该环节时效与破损率，与承运方对齐改进措施",
    "价格": "复核定价与活动规则说明，避免用户对优惠产生误解",
    "服务": "复盘客服/售后处理记录，更新话术与处理时效标准",
    "功能": "产品评估该功能的反馈量与影响面，纳入下个版本需求池并明确排期",
    "内容": "内容团队复核该主题差评样本，明确内容质量或更新频率的改进项",
    "账号与付费": "核查登录/支付链路与退款流程，优先修复高频阻断点",
}


def _pct(num: float, den: float) -> float:
    return round(num / den * 100, 1) if den else 0.0


def _numbers(text: str) -> set[str]:
    return {m.group(1) for m in _NUM_RE.finditer(text or "")}


def _to_float(token: str) -> float | None:
    try:
        return float(token)
    except (TypeError, ValueError):
        return None


def find_unverified_numbers(text: str, stats: dict) -> list[str]:
    """找出文案里出现、但输入统计 JSON 里没有的数字（防编造核验）。

    数值等价视为通过：模型写「50%」「70%」与统计里的 50.0 / 70.0 是同一个数，
    不因小数位数写法不同被误判为编造。
    """
    allowed_tokens = _numbers(json.dumps(stats, ensure_ascii=False))
    allowed_vals = [v for t in allowed_tokens if (v := _to_float(t)) is not None]
    bad: list[str] = []
    for n in sorted(_numbers(text)):
        v = _to_float(n)
        if v is None or not any(abs(v - a) <= 1e-9 for a in allowed_vals):
            bad.append(n)
    return bad


def _make_client(client: LLMClient | None) -> tuple[LLMClient | None, dict]:
    cfg = get_llm_config()
    if client is not None:
        return client, {**cfg, "configured": True}
    if not cfg.get("configured"):
        return None, cfg
    try:
        return LLMClient(cfg), cfg
    except Exception:
        return None, cfg


def _scenario_name(scenario_key: str | None) -> str:
    try:
        return load_scenario_config()["scenarios"][scenario_key or "movie"]["name"]
    except Exception:
        return "用户评论"


# ---------------------------------------------------------------------------
# 引用原句
# ---------------------------------------------------------------------------
def quotes_for_topic(
    payload: dict,
    topic: str,
    sentiment: str | None = None,
    limit: int = 3,
) -> list[dict]:
    """取某主题的原文证据（带 comment_id），按紧急度（高→低）排序并去重。"""
    reviews = {str(r.get("review_id")): r for r in payload.get("reviews", [])}
    rank = {"high": 3, "medium": 2, "low": 1}
    items: list[dict] = []
    seen: set[str] = set()
    for a in payload.get("aspects", []):
        if str(a.get("aspect", "")) != topic:
            continue
        if sentiment is not None and str(a.get("sentiment", "")) != sentiment:
            continue
        rid = str(a.get("review_id", ""))
        if rid in seen:
            continue
        seen.add(rid)
        review = reviews.get(rid, {})
        quote = str(a.get("evidence", "") or "").strip() or str(review.get("content", ""))[:48]
        items.append(
            {
                "comment_id": rid,
                "quote": quote,
                "content": str(review.get("content", "")),
                "sentiment": str(a.get("sentiment", "")),
                "urgency": str(a.get("urgency", "low")),
            }
        )
    if sentiment == "negative":
        items.sort(key=lambda x: -rank.get(x["urgency"], 0))
    return items[: max(0, int(limit))]


# ---------------------------------------------------------------------------
# 确定性文案：摘要 / 周报 / 任务 / 话术
# ---------------------------------------------------------------------------
def rule_theme_summary(theme: dict, payload: dict) -> str:
    """确定性主题摘要：基于该主题最高频的正/负证据片段。"""
    topic = theme["topic"]
    pos = quotes_for_topic(payload, topic, "positive", 5)
    neg = quotes_for_topic(payload, topic, "negative", 5)
    p, n, mentions = theme["positive"], theme["negative"], theme["mentions"]
    p_quote = pos[0]["quote"] if pos else ""
    n_quote = neg[0]["quote"] if neg else ""
    if p >= n and p > 0 and p_quote:
        text = f"好评为主：『{p_quote}』"
        if n > 0:
            text += f"，另有 {n} 条吐槽"
    elif n > 0 and n_quote:
        text = f"吐槽集中：『{n_quote}』"
    elif p_quote:
        text = f"评价正面：『{p_quote}』"
    else:
        text = "评价以中性陈述为主"
    if mentions > p + n and p + n > 0:
        text += f"（共 {mentions} 条提及）"
    return text if len(text) <= 60 else text[:59] + "…"


def suggest_action(topic: str, group: str, negative: int, neg_rate: float) -> str:
    base = GROUP_ACTION.get(group) or "由对应负责人复盘高频差评原句，输出可执行的改进项并明确验收标准"
    return f"围绕「{topic}」的 {negative} 条负面反馈（负面提及率 {neg_rate}%）：{base}。"


def _weekly_stats(analysis: dict, payload: dict, scenario_key: str | None) -> dict:
    k = analysis["kpis"]
    q = analysis["qoq"]
    t = analysis["trend"]
    good_topics = sorted(
        [x for x in analysis["themes"] if x["positive"] > 0],
        key=lambda x: (-x["positive"], -x["pos_rate"], x["topic"]),
    )[:3]
    pains = analysis["pains_top"][:3]

    def _brief(topic: dict, senti: str) -> dict:
        qs = quotes_for_topic(payload, topic["topic"], senti, 3)
        return {
            "主题": topic["topic"],
            "提及数": topic["mentions"],
            "正向数": topic["positive"],
            "负面数": topic["negative"],
            "负面提及率(%)": topic["neg_rate"],
            "优先级分": topic["priority_score"],
            "代表原文": [{"comment_id": x["comment_id"], "原文": x["content"][:80]} for x in qs],
        }

    stats = {
        "场景": _scenario_name(scenario_key or analysis["meta"].get("scenario")),
        "有效评论数": k["n_valid"],
        "好评率(%)": k["good_rate"],
        "情感分布": {"正向": k["positive"], "中性": k["neutral"], "负向": k["negative"]},
        "TOP好评点": [_brief(x, "positive") for x in good_topics],
        "TOP核心痛点": [_brief(x, "negative") for x in pains],
        "环比": (
            {
                "前段负面率(%)": q["neg_before"],
                "后段负面率(%)": q["neg_after"],
                "负面率变化(pp)": q["neg_delta_pp"],
                "前段好评率(%)": q["good_before"],
                "后段好评率(%)": q["good_after"],
                "好评率变化(pp)": q["good_delta_pp"],
                "前段条数": q["n_before"],
                "后段条数": q["n_after"],
            }
            if q.get("available")
            else None
        ),
        "异常预警": [
            {
                "日期": a["date"],
                "当日负面率(%)": a["neg_rate"],
                "基线负面率(%)": a["baseline"],
                "偏离(pp)": a["rise_pp"],
                "z值": a["z"],
                "当日样本数": a["total"],
            }
            for a in t.get("anomalies", [])
        ],
    }
    return stats


def rule_weekly_report(analysis: dict, payload: dict, scenario_key: str | None) -> str:
    k = analysis["kpis"]
    q = analysis["qoq"]
    t = analysis["trend"]
    name = _scenario_name(scenario_key or analysis["meta"].get("scenario"))

    lines: list[str] = ["## 一、整体口碑概况"]
    overview = (
        f"本期共分析有效评论 **{k['n_valid']}** 条，整体好评率 **{k['good_rate']}%**"
        f"（正向 {k['positive']} 条 / 中性 {k['neutral']} 条 / 负向 {k['negative']} 条）。"
    )
    if q.get("available"):
        trend_word = "上升" if q["neg_delta_pp"] >= 0 else "下降"
        overview += (
            f"环比看，负面率由前段 {q['neg_before']}% 变为后段 {q['neg_after']}%"
            f"（{trend_word} {abs(q['neg_delta_pp'])}pp），好评率变化 {q['good_delta_pp']:+.1f}pp。"
        )
    else:
        overview += f"（环比未计算：{q.get('reason', '样本不足')}。）"
    lines += [overview, ""]

    if t.get("anomalies"):
        lines.append("**异常预警**：" + "；".join(
            f"{a['date']} 负面率 {a['neg_rate']}%（高于基线 {a['baseline']}%，+{a['rise_pp']}pp，n={a['total']}）"
            for a in t["anomalies"]
        ) + "。")
    else:
        lines.append(f"**异常预警**：{t.get('anomaly_note', '未检测到显著异常')}。")
    lines.append("")

    lines.append("## 二、TOP3 好评点")
    good_topics = sorted(
        [x for x in analysis["themes"] if x["positive"] > 0],
        key=lambda x: (-x["positive"], -x["pos_rate"], x["topic"]),
    )[:3]
    if good_topics:
        for i, theme in enumerate(good_topics, start=1):
            qs = quotes_for_topic(payload, theme["topic"], "positive", 1)
            quote = f"如：『{qs[0]['quote']}』（{qs[0]['comment_id']}）。" if qs else ""
            lines.append(
                f"{i}. **{theme['topic']}**：正向提及 {theme['positive']} 条（共 {theme['mentions']} 条提及，好评占比 {theme['pos_rate']}%）。{quote}"
            )
    else:
        lines.append("- 本期未识别到明确的正向主题。")
    lines.append("")

    lines.append("## 三、TOP3 核心痛点")
    pains = analysis["pains_top"][:3]
    if pains:
        for i, theme in enumerate(pains, start=1):
            qs = quotes_for_topic(payload, theme["topic"], "negative", 1)
            quote = f"典型原话：『{qs[0]['quote']}』（{qs[0]['comment_id']}）。" if qs else ""
            lines.append(
                f"{i}. **{theme['topic']}**：负面 {theme['negative']} 条，负面提及率 {theme['neg_rate']}%，"
                f"优先级分 {theme['priority_score']}。{quote}"
            )
    else:
        lines.append("- 本期未识别到明确的负面痛点。")
    lines.append("")

    lines.append("## 四、本周优化建议")
    tasks = build_tasks(analysis, payload)[:3]
    if tasks:
        for i, task in enumerate(tasks, start=1):
            lines.append(f"{i}. **[{task['priority']}] {task['topic']}**（{task['negative']} 条负面，优先级分 {task['priority_score']}）：{task['action']}")
    else:
        lines.append("- 暂无需要跟进的负面痛点，建议保持现有节奏并持续监测。")
    lines.append("")
    lines.append(f"*（{name} · 规则模板生成，数字均来自本次统计）*")
    return "\n".join(lines)


def build_tasks(
    analysis: dict,
    payload: dict,
    status_map: dict[str, str] | None = None,
) -> list[dict]:
    """确定性改进任务清单：痛点按 priority_score 降序，状态来自 storage。"""
    status_map = status_map or {}
    scenario_key = analysis["meta"].get("scenario")
    tasks: list[dict] = []
    pains = sorted(analysis["pains"], key=lambda x: (-x["priority_score"], -x["negative"], x["topic"]))
    for i, theme in enumerate(pains, start=1):
        score = theme["priority_score"]
        priority = "P0" if score >= 110 else ("P1" if score >= 70 else "P2")
        qs = quotes_for_topic(payload, theme["topic"], "negative", 3)
        status_key = status_map.get(theme["topic"], "todo")
        tasks.append(
            {
                "rank": i,
                "priority": priority,
                "topic": theme["topic"],
                "group": theme["group"],
                "negative": theme["negative"],
                "mentions": theme["mentions"],
                "neg_rate": theme["neg_rate"],
                "priority_score": score,
                "top_urgency": theme["top_urgency"] or "low",
                "action": suggest_action(theme["topic"], theme["group"], theme["negative"], theme["neg_rate"]),
                "evidence": qs[0]["quote"] if qs else "",
                "evidence_detail": qs,
                "review_ids": ";".join(x["comment_id"] for x in qs),
                "status": status_key,
                "status_cn": STATUS_CN.get(status_key, "待处理"),
            }
        )
    return tasks


def _topic_stats(analysis: dict, topic: str) -> dict:
    for t in analysis["themes"]:
        if t["topic"] == topic:
            return {
                "主题": t["topic"],
                "分组": t["group"],
                "提及数": t["mentions"],
                "负面条数": t["negative"],
                "正面条数": t["positive"],
                "负面提及率(%)": t["neg_rate"],
                "最高紧急度": t["top_urgency"] or "low",
                "优先级分": t["priority_score"],
            }
    return {"主题": topic, "提及数": 0, "负面条数": 0, "负面提及率(%)": 0}


def rule_action_text(action_type: str, topic: str, stats: dict, quotes: list[dict]) -> str:
    """无 LLM 时的确定性文案模板。"""
    neg = stats.get("负面条数", 0)
    rate = stats.get("负面提及率(%)", 0)
    ids = "、".join(x["comment_id"] for x in quotes)
    id_line = f"\n\n> 依据评论：{ids}" if ids else ""
    if action_type == "reply":
        return (
            f"您好，非常抱歉给您带来不好的体验。关于您提到的「{topic}」相关问题"
            f"（近 {stats.get('提及数', 0)} 条评论提及，其中 {neg} 条为负面反馈，负面提及率 {rate}%），"
            "我们已完整记录并反馈至相关团队核查与改进，后续进展会在评论区同步。"
            "感谢您的反馈与监督。" + id_line
        )
    if action_type == "prd":
        evid_lines = "\n".join(f"- {x['comment_id']}：『{x['content'][:80] or x['quote']}』" for x in quotes) or "- 暂无原文证据"
        return (
            f"### 问题描述\n「{topic}」主题存在集中负面反馈：{neg} 条负面评论，负面提及率 {rate}%。\n\n"
            f"### 证据\n{evid_lines}\n\n"
            f"### 影响面\n该主题共被 {stats.get('提及数', 0)} 条评论提及，负面占比 {rate}%，最高紧急度 {stats.get('最高紧急度', 'low')}，优先级分 {stats.get('优先级分', 0)}。\n\n"
            f"### 改进建议\n{suggest_action(topic, stats.get('分组', ''), neg, rate)}\n\n"
            "### 验收标准\n1. 改进上线后连续两周监测该主题负面提及率；2. 负面提及率较当前下降不少于 5 个百分点；3. 同类负面原句不再出现在新增评论中。"
            + id_line
        )
    # soothe
    return (
        f"很抱歉「{topic}」相关的体验没有达到您的预期。您的反馈我们已逐条记录"
        f"（当前共 {neg} 条同类负面反馈），并已同步给负责团队跟进改进。"
        "感谢您愿意直接告诉我们问题所在，也欢迎后续继续监督我们的改进。" + id_line
    )


# ---------------------------------------------------------------------------
# 对外：LLM 生成（带校验与模板兜底）
# ---------------------------------------------------------------------------
def generate_theme_summaries(
    analysis: dict,
    payload: dict,
    client: LLMClient | None = None,
    *,
    top: int = 6,
) -> dict[str, dict]:
    """为 TOP 主题生成观点摘要；返回 {topic: {summary, source}}。"""
    client, _cfg = _make_client(client)
    out: dict[str, dict] = {}
    themes = analysis.get("themes_top", [])[: max(1, int(top))]
    scenario_key = analysis["meta"].get("scenario", "movie")
    for theme in themes:
        topic = theme["topic"]
        fallback = rule_theme_summary(theme, payload)
        if client is None:
            out[topic] = {"summary": fallback, "source": "rule"}
            continue
        pos = quotes_for_topic(payload, topic, "positive", 3)
        neg = quotes_for_topic(payload, topic, "negative", 3)
        evidences = [x["quote"] for x in (pos + neg)][:5]
        try:
            system, user = build_summary_messages(
                scenario_key, topic, theme["mentions"], theme["positive"], theme["negative"], evidences
            )
            parsed, _usage = client.complete_json(system, user, max_tokens=300, temperature=0.0)
            text = str(parsed.get("summary", "")).strip() if isinstance(parsed, dict) else ""
            if not text or len(text) < 6 or len(text) > 120:
                raise LLMError("摘要长度不合法")
            stats = {
                "主题": topic,
                "提及数": theme["mentions"],
                "正向数": theme["positive"],
                "负向数": theme["negative"],
                "证据": evidences,
            }
            if find_unverified_numbers(text, stats):
                raise LLMError("摘要出现输入之外的事实性数字")
            out[topic] = {"summary": text, "source": "llm"}
        except Exception:
            out[topic] = {"summary": fallback, "source": "rule"}
    return out


def generate_weekly_report(
    analysis: dict,
    payload: dict,
    client: LLMClient | None = None,
) -> dict:
    """生成口碑周报。返回 {text, source, model, prompt_version, warning}。"""
    scenario_key = analysis["meta"].get("scenario", "movie")
    stats = _weekly_stats(analysis, payload, scenario_key)
    fallback = rule_weekly_report(analysis, payload, scenario_key)
    client, _cfg = _make_client(client)
    if client is None:
        return {
            "text": fallback,
            "source": "rule",
            "model": "rule-template",
            "prompt_version": PROMPT_VERSION,
            "warning": "",
        }

    system, user = build_weekly_report_messages(scenario_key, stats)
    try:
        parsed, _usage = client.complete_json(system, user, max_tokens=1800, temperature=0.0)
        text = str(parsed.get("report", "")).strip() if isinstance(parsed, dict) else ""
        if len(text) < 80:
            raise LLMError("周报内容过短")
        bad = find_unverified_numbers(text, stats)
        if bad:
            # 数字核验不通过：重试一次
            parsed, _usage = client.complete_json(system, user, max_tokens=1800, temperature=0.0)
            text = str(parsed.get("report", "")).strip() if isinstance(parsed, dict) else ""
            bad = find_unverified_numbers(text, stats)
            if len(text) < 80 or bad:
                raise LLMError("数字核验未通过")
        return {
            "text": text,
            "source": "llm",
            "model": client.model,
            "prompt_version": PROMPT_VERSION,
            "warning": "",
        }
    except Exception as err:
        return {
            "text": fallback,
            "source": "rule_fallback",
            "model": "rule-template",
            "prompt_version": PROMPT_VERSION,
            "warning": f"LLM 生成未通过校验（{str(err)[:80]}），已回退为规则模板。",
        }


def generate_action_text(
    action_type: str,
    topic: str,
    analysis: dict,
    payload: dict,
    client: LLMClient | None = None,
) -> dict:
    """生成单类痛点评论文案（reply / prd / soothe）。返回 {text, source, model, citations, warning}。"""
    scenario_key = analysis["meta"].get("scenario", "movie")
    stats = _topic_stats(analysis, topic)
    quotes = quotes_for_topic(payload, topic, "negative", 5)
    citations = [x["comment_id"] for x in quotes]
    fallback = rule_action_text(action_type, topic, stats, quotes)
    label = ACTION_TYPES.get(action_type, action_type)
    client, _cfg = _make_client(client)
    if client is None:
        return {
            "text": fallback,
            "source": "rule",
            "model": "rule-template",
            "citations": citations,
            "warning": "",
            "action_type": action_type,
            "label": label,
        }

    llm_stats = {
        "主题": topic,
        "提及数": stats.get("提及数", 0),
        "负面条数": stats.get("负面条数", 0),
        "负面提及率(%)": stats.get("负面提及率(%)", 0),
        "优先级分": stats.get("优先级分", 0),
    }
    llm_quotes = [{"comment_id": x["comment_id"], "原文": x["content"][:120]} for x in quotes]
    system, user = build_action_messages(scenario_key, action_type, topic, llm_stats, llm_quotes)
    try:
        parsed, _usage = client.complete_json(system, user, max_tokens=900, temperature=0.0)
        text = str(parsed.get("content", "")).strip() if isinstance(parsed, dict) else ""
        if len(text) < 20:
            raise LLMError("文案内容过短")
        allowed_stats = {**llm_stats, "引用": llm_quotes, "主题名": topic}
        bad = find_unverified_numbers(text, allowed_stats)
        if bad:
            raise LLMError("文案出现输入之外的事实性数字")
        return {
            "text": text,
            "source": "llm",
            "model": client.model,
            "citations": citations,
            "warning": "",
            "action_type": action_type,
            "label": label,
        }
    except Exception as err:
        return {
            "text": fallback,
            "source": "rule_fallback",
            "model": "rule-template",
            "citations": citations,
            "warning": f"LLM 生成未通过校验（{str(err)[:80]}），已回退为规则模板。",
            "action_type": action_type,
            "label": label,
        }


# ---------------------------------------------------------------------------
# L1 智能舆情洞察摘要（带数字核验，失败自动回退规则摘要）
# ---------------------------------------------------------------------------
def _insight_llm_stats(
    analysis: dict,
    payload: dict,
    scenario_key: str | None,
    comparison: dict | None,
    scope_label: str,
) -> dict:
    """只把统计与代表原声喂给 LLM，避免它接触全量原文编造结论。"""
    from decision import prioritize_pains

    k = analysis.get("kpis", {}) or {}
    q = analysis.get("qoq", {}) or {}
    trend = analysis.get("trend", {}) or {}
    stats: dict = {
        "范围": scope_label,
        "场景": _scenario_name(scenario_key),
        "有效评论数": int(k.get("n_valid", 0) or 0),
        "原始评论数": int(k.get("n_raw", 0) or 0),
        "失败跳过": int(k.get("n_skipped", 0) or 0),
        "好评率(%)": float(k.get("good_rate", 0.0) or 0.0),
        "情感粒度": "二分类" if str(k.get("mode", "three")) == "two" else "三分类",
    }
    pcts = (analysis.get("sentiment", {}) or {}).get("pcts", []) or []
    if len(pcts) >= 2:
        stats["负面占比(%)"] = round(float(pcts[1] if str(k.get("mode", "three")) == "two" else pcts[-1]), 1)
    if q.get("available"):
        stats["前后半段环比"] = {
            "好评率变化(pp)": q.get("good_delta_pp", 0.0),
            "负面率变化(pp)": q.get("neg_delta_pp", 0.0),
            "前段好评率(%)": q.get("good_before", 0.0),
            "后段好评率(%)": q.get("good_after", 0.0),
        }
    if comparison and comparison.get("available"):
        stats["周期对比"] = {
            "结论": comparison.get("verdict", ""),
            "当前期好评率(%)": comparison["current"]["good_rate"],
            "基准期好评率(%)": comparison["base"]["good_rate"],
            "好评率变化(pp)": comparison.get("delta_good_pp", 0.0),
            "负面率变化(pp)": comparison.get("delta_neg_pp", 0.0),
        }
    stats["异常日"] = [
        {"日期": a.get("date", ""), "负面率(%)": a.get("neg_rate", 0), "基线(%)": a.get("baseline", 0), "上升(pp)": a.get("rise_pp", 0), "样本": a.get("total", 0)}
        for a in trend.get("anomalies", [])[:3]
    ]
    stats["重点痛点"] = [
        {
            "主题": x["topic"],
            "业务分级": x["tier"],
            "负面条数": x["negative"],
            "负面提及率(%)": round(x["neg_rate"], 1),
            "优先级分": x["priority_score"],
            "用户原声": [str(qq.get("quote", "")) for qq in x["quotes"][:2]],
        }
        for x in prioritize_pains(analysis, payload, scenario_key, limit=4)
    ]
    pos_themes = sorted(
        [t for t in analysis.get("themes", []) or [] if int(t.get("positive", 0) or 0) > 0],
        key=lambda t: (-int(t.get("positive", 0)), -float(t.get("pos_rate", 0.0)), t["topic"]),
    )[:3]
    stats["正向主题"] = [
        {
            "主题": t["topic"],
            "正向条数": t["positive"],
            "提及条数": t["mentions"],
            "原声": [str(qq.get("quote", "")) for qq in quotes_for_topic(payload, t["topic"], "positive", 1)],
        }
        for t in pos_themes
    ]
    return stats


def generate_insight_brief(
    analysis: dict,
    payload: dict,
    client: LLMClient | None = None,
    *,
    comparison: dict | None = None,
    scope_label: str = "全部评论",
) -> dict:
    """生成顶部洞察摘要；无 Key 用规则版，有 Key 走 LLM 并做结构与数字核验。"""
    from decision import build_rule_insight_brief

    scenario_key = analysis["meta"].get("scenario", "movie")
    fallback = build_rule_insight_brief(
        analysis, payload, scenario_key, comparison=comparison, scope_label=scope_label
    )
    client, _cfg = _make_client(client)
    if client is None:
        return {**fallback, "source": "rule", "model": "rule-template", "warning": ""}

    stats = _insight_llm_stats(analysis, payload, scenario_key, comparison, scope_label)
    system, user = build_insight_messages(scenario_key, stats)
    try:
        parsed, _usage = client.complete_json(system, user, max_tokens=800, temperature=0.0)
        if not isinstance(parsed, dict):
            raise LLMError("输出不是 JSON 对象")
        raw_bullets = parsed.get("bullets")
        if not isinstance(raw_bullets, list) or not (3 <= len(raw_bullets) <= 5):
            raise LLMError("洞察条数不在 3–5 条之间")
        bullets: list[dict] = []
        tones = {"info", "risk", "good", "action"}
        for item in raw_bullets:
            if not isinstance(item, dict):
                raise LLMError("洞察条目格式错误")
            tag = str(item.get("tag") or "").strip()[:12]
            title = str(item.get("title") or "").strip()[:40]
            text = str(item.get("text") or "").strip()[:160]
            tone = str(item.get("tone") or "info").strip()
            if not tag or not title or not text:
                raise LLMError("洞察条目缺少字段")
            bullets.append({"tag": tag, "tone": tone if tone in tones else "info", "title": title, "text": text})
        alert = None
        raw_alert = parsed.get("alert")
        if isinstance(raw_alert, dict) and str(raw_alert.get("title") or "").strip():
            alert = {
                "level": "risk",
                "title": str(raw_alert.get("title") or "").strip()[:30],
                "text": str(raw_alert.get("text") or "").strip()[:120],
            }
        checked = " ".join([b["title"] + " " + b["text"] for b in bullets] + ([alert["title"] + " " + alert["text"]] if alert else []))
        bad = find_unverified_numbers(checked, stats)
        if bad:
            raise LLMError(f"出现输入外的数字：{'、'.join(bad[:3])}")
        return {
            "scope": scope_label,
            "source": "llm",
            "model": client.model,
            "warning": "",
            "alert": alert,
            "bullets": bullets,
        }
    except Exception as err:
        return {
            **fallback,
            "source": "rule_fallback",
            "model": "rule-template",
            "warning": f"LLM 摘要未通过校验（{str(err)[:80]}），已回退为规则洞察。",
        }


class AsyncBriefRunner:
    """洞察摘要后台任务表：大模型生成放线程里跑，页面首屏不被阻塞。

    - start(key, work)：为 key 启动后台任务（同一 key 只跑一个）；并发已满时返回 False 不排队；
    - poll(key)：返回 (status, value, error)，status ∈ missing / running / done；
    - 线程安全：所有读写都在锁内；完成结果超过 ttl 秒自动清理，最多保留 ~48 条。
    """

    def __init__(self, max_running: int = 4, ttl: float = 900.0) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._max_running = max(1, int(max_running))
        self._ttl = max(60.0, float(ttl))

    def _prune_locked(self, now: float) -> None:
        for key, job in list(self._jobs.items()):
            if job.get("status") == "done" and now - float(job.get("finished", 0.0)) > self._ttl:
                self._jobs.pop(key, None)
        done = [(k, v) for k, v in self._jobs.items() if v.get("status") == "done"]
        if len(done) > 48:
            done.sort(key=lambda kv: float(kv[1].get("finished", 0.0)))
            for key, _ in done[: len(done) - 24]:
                self._jobs.pop(key, None)

    def start(self, key: str, work: Callable[[], dict]) -> bool:
        """启动后台任务；已在运行返回 False（不重复启动），并发已满返回 False（不排队）。"""
        with self._lock:
            self._prune_locked(time.time())
            existing = self._jobs.get(key)
            if existing is not None and existing.get("status") == "running":
                return False
            running = sum(1 for v in self._jobs.values() if v.get("status") == "running")
            if existing is None and running >= self._max_running:
                return False
            self._jobs[key] = {"status": "running", "started": time.time(), "finished": 0.0, "value": None, "error": ""}

        def _run() -> None:
            value: dict | None = None
            error = ""
            try:
                result = work()
                value = result if isinstance(result, dict) else None
                if value is None:
                    error = "后台任务返回类型异常"
            except Exception as err:  # noqa: BLE001 - 后台任务失败交由主线程回退规则版
                error = f"{type(err).__name__}: {str(err)[:120]}"
            with self._lock:
                self._jobs[key] = {
                    "status": "done",
                    "started": time.time(),
                    "finished": time.time(),
                    "value": value,
                    "error": error,
                }

        threading.Thread(target=_run, daemon=True, name="rl-insight-brief").start()
        return True

    def poll(self, key: str) -> tuple[str, dict | None, str]:
        with self._lock:
            job = self._jobs.get(key)
            if not job:
                return "missing", None, ""
            if job.get("status") == "running":
                return "running", None, ""
            return "done", job.get("value"), str(job.get("error") or "")

