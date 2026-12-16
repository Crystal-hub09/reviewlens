"""Day 4 单测：评测（golden labels / 混淆矩阵 / 现场抽标）、文案生成与防幻觉、导出。"""

from __future__ import annotations

import re

import pandas as pd
import pytest

from analytics import analyze, compare_periods, default_compare_ranges, load_demo_result
from evaluation import (
    confusion_dataframe,
    evaluate,
    evaluate_live,
    load_golden,
    split_aspects,
)
from export import (
    aspects_csv_bytes,
    build_markdown_report,
    reviews_csv_bytes,
    tasks_csv_bytes,
)
from insights import (
    build_tasks,
    find_unverified_numbers,
    generate_action_text,
    generate_theme_summaries,
    generate_weekly_report,
    rule_weekly_report,
)


def _movie():
    payload = load_demo_result("movie")
    analysis = analyze(payload, sentiment_mode="three", top_n=10)
    return payload, analysis


class _FakeClient:
    model = "fake-llm"

    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    def complete_json(self, system, user, *, max_tokens=2048, temperature=0.0):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply, {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


# ---------------------------------------------------------------------------
# 评测
# ---------------------------------------------------------------------------
def test_split_aspects_handles_separators_and_empty():
    assert split_aspects("故事逻辑;节奏") == {"故事逻辑", "节奏"}
    assert split_aspects("节奏；结局") == {"节奏", "结局"}
    assert split_aspects("") == set()
    assert split_aspects(None) == set()
    assert split_aspects(float("nan")) == set()


def test_golden_labels_file_is_valid_sixty_rows():
    g = load_golden("movie")
    assert g is not None and len(g) == 60
    assert set(g["human_sentiment"]) <= {"positive", "neutral", "negative"}
    assert g["review_id"].is_unique


def test_evaluate_movie_returns_consistent_metrics():
    payload, _ = _movie()
    ev = evaluate(payload, load_golden("movie"))
    assert ev["available"] is True
    assert ev["n"] == 60 and ev["missing"] == 0
    assert ev["sentiment_agreement"] == round(ev["sentiment_match"] / 60 * 100, 1)
    assert ev["aspect_exact_agreement"] == round(ev["aspect_exact_match"] / 60 * 100, 1)
    assert 0 <= ev["aspect_hit_rate"] <= 100
    assert sum(sum(row) for row in ev["confusion"]) == 60
    # 规则引擎与人工标注不可能完全一致（证明评测不是硬编码 100%）
    assert ev["sentiment_agreement"] < 100
    assert len(ev["mismatches"]) == 60 - ev["sentiment_match"]
    df = confusion_dataframe(ev["confusion"], ev["labels_cn"])
    assert list(df.columns) == ["人工 \\ AI", "AI·正向", "AI·中性", "AI·负向"]
    assert len(df) == 3


def test_evaluate_handles_missing_golden_and_mismatched_ids():
    payload, _ = _movie()
    assert evaluate(payload, None)["available"] is False
    fake = pd.DataFrame(
        [{"review_id": "NOT_EXIST", "human_sentiment": "positive", "human_aspects": "节奏"}]
    )
    res = evaluate(payload, fake)
    assert res["available"] is False
    assert res["missing"] == 1


def test_evaluate_live_ignores_unlabeled_and_computes_agreement():
    sample = [
        {"ai_sentiment": "positive", "ai_aspects": {"节奏"}, "human_sentiment": "positive", "human_aspects": {"节奏"}},
        {"ai_sentiment": "negative", "ai_aspects": {"节奏"}, "human_sentiment": "neutral", "human_aspects": {"节奏", "结局"}},
        {"ai_sentiment": "positive", "ai_aspects": set(), "human_sentiment": None, "human_aspects": set()},
    ]
    res = evaluate_live(sample)
    assert res["total"] == 3 and res["labeled"] == 2 and res["n"] == 2
    assert res["sentiment_agreement"] == 50.0
    assert res["aspect_exact_agreement"] == 50.0
    assert res["aspect_hit_rate"] == 66.7  # 人工 3 个主题中命中 2 个
    assert len(res["sentiment_mismatches"]) == 1


# ---------------------------------------------------------------------------
# 文案生成：规则模板 + 防幻觉 + 回退
# ---------------------------------------------------------------------------
def test_rule_weekly_report_has_four_sections_and_only_real_numbers():
    payload, analysis = _movie()
    text = rule_weekly_report(analysis, payload, "movie")
    for heading in ("## 一、整体口碑概况", "## 二、TOP3 好评点", "## 三、TOP3 核心痛点", "## 四、本周优化建议"):
        assert heading in text
    k = analysis["kpis"]
    assert str(k["n_valid"]) in text and f"{k['good_rate']}%" in text
    # 异常预警 & 环比都写进概况
    assert "2026-12-03" in str(analysis["trend"]["anomaly_note"]) and "环比" in text


def test_find_unverified_numbers_detects_fabrication():
    stats = {"有效评论数": 66, "好评率(%)": 45.5, "情感": {"正向": 30}}
    assert find_unverified_numbers("共 66 条，好评率 45.5%，正向 30 条", stats) == []
    assert find_unverified_numbers("共 66 条，其中 999 条严重投诉", stats) == ["999"]


def test_weekly_report_without_client_uses_rule_template():
    payload, analysis = _movie()
    res = generate_weekly_report(analysis, payload, client=None)
    assert res["source"] == "rule"
    assert res["model"] == "rule-template"
    assert res["warning"] == ""
    assert "整体口碑概况" in res["text"]


def test_weekly_report_llm_success_and_fabrication_fallback():
    payload, analysis = _movie()
    k = analysis["kpis"]
    good_text = (
        "## 一、整体口碑概况\n本期有效评论 " + str(k["n_valid"]) + " 条，整体好评率 " + str(k["good_rate"]) + "%。"
        + "整体口碑保持稳定，正向反馈主要集中在体验相关主题，负面反馈需要关注重点痛点并持续跟进改进。"
    )
    client = _FakeClient({"report": good_text})
    res = generate_weekly_report(analysis, payload, client=client)
    assert res["source"] == "llm" and res["text"] == good_text and client.calls == 1

    # 编造数字：重试一次仍不通过 → 回退规则模板
    bad_text = good_text + "另有 888 条投诉尚未处理。"
    client2 = _FakeClient({"report": bad_text})
    res2 = generate_weekly_report(analysis, payload, client=client2)
    assert res2["source"] == "rule_fallback"
    assert "规则模板" in res2["text"] or "整体口碑概况" in res2["text"]
    assert "888" not in res2["text"]
    assert client2.calls == 2
    assert "未通过校验" in res2["warning"]

    # LLM 抛异常 → 回退
    client3 = _FakeClient(RuntimeError("timeout"))
    res3 = generate_weekly_report(analysis, payload, client=client3)
    assert res3["source"] == "rule_fallback"


def test_action_text_rule_template_includes_citations_and_stats():
    payload, analysis = _movie()
    topic = analysis["pains_top"][0]["topic"]
    for action_type in ("reply", "prd", "soothe"):
        res = generate_action_text(action_type, topic, analysis, payload, client=None)
        assert res["source"] == "rule"
        assert topic in res["text"]
        assert res["citations"], "应带引用评论 ID"
        for cid in res["citations"]:
            assert cid in res["text"] or cid in res["citations"]
        assert res["label"]
    assert "验收标准" in generate_action_text("prd", topic, analysis, payload)["text"]


def test_action_text_llm_success_and_fabrication_fallback():
    payload, analysis = _movie()
    topic = analysis["pains_top"][0]["topic"]
    good = "您好，非常抱歉给您带来不好的体验，我们已记录并反馈相关团队跟进改进，感谢您的反馈。"
    res = generate_action_text("reply", topic, analysis, payload, client=_FakeClient({"content": good}))
    assert res["source"] == "llm" and res["text"] == good

    bad = good + "已有 7777 位用户投诉。"
    client = _FakeClient({"content": bad})
    res2 = generate_action_text("reply", topic, analysis, payload, client=client)
    assert res2["source"] == "rule_fallback" and "7777" not in res2["text"]
    assert client.calls == 1  # 文案生成不做二次重试，直接回退


def test_theme_summaries_without_client_are_deterministic():
    payload, analysis = _movie()
    out = generate_theme_summaries(analysis, payload, client=None, top=3)
    assert len(out) == 3
    for topic, item in out.items():
        assert item["source"] == "rule"
        assert len(item["summary"]) <= 60
        assert topic in [t["topic"] for t in analysis["themes_top"]]


def test_theme_summary_llm_fabrication_falls_back():
    payload, analysis = _movie()
    good = "好评为主，节奏紧凑获得认可，另有部分吐槽"
    res = generate_theme_summaries(analysis, payload, client=_FakeClient({"summary": good}), top=1)
    item = next(iter(res.values()))
    assert item == {"summary": good, "source": "llm"}
    bad = {"summary": "共有 12345 条评论提到该主题"}
    res2 = generate_theme_summaries(analysis, payload, client=_FakeClient(bad), top=1)
    item2 = next(iter(res2.values()))
    assert item2["source"] == "rule" and "12345" not in item2["summary"]


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------
def test_csv_exports_have_bom_and_expected_rows():
    payload, _ = _movie()
    r_bytes = reviews_csv_bytes(payload)
    a_bytes = aspects_csv_bytes(payload)
    assert r_bytes.startswith(b"\xef\xbb\xbf")
    assert a_bytes.startswith(b"\xef\xbb\xbf")
    r_df = pd.read_csv(pd.io.common.BytesIO(r_bytes))
    a_df = pd.read_csv(pd.io.common.BytesIO(a_bytes))
    assert len(r_df) == 99 and len(a_df) == len(payload["aspects"])
    assert {"评论ID", "AI情感", "主题", "证据片段"} <= set(r_df.columns)


def test_tasks_csv_contains_priority_and_status():
    payload, analysis = _movie()
    tasks = build_tasks(analysis, payload, {"台词": "doing"})
    df = pd.read_csv(pd.io.common.BytesIO(tasks_csv_bytes(tasks)))
    assert {"优先级", "问题主题", "负面提及数", "优先级分", "建议动作", "状态"} <= set(df.columns)
    assert len(df) == len(tasks)
    doing = df[df["问题主题"] == "台词"]
    assert not doing.empty and doing.iloc[0]["状态"] == "进行中"


def test_markdown_report_includes_period_compare_only_when_available():
    payload, analysis = _movie()
    ranges = default_compare_ranges(payload)
    cmp = compare_periods(payload, ranges["base"], ranges["current"])
    md = build_markdown_report(analysis=analysis, payload=payload, period_compare=cmp)
    assert "- **周期对比**：" in md
    assert cmp["verdict_text"] in md
    md_plain = build_markdown_report(analysis=analysis, payload=payload)
    assert "周期对比" not in md_plain


def test_markdown_report_contains_all_sections_and_appendix():
    payload, analysis = _movie()
    tasks = build_tasks(analysis, payload)
    wr = {"text": "## 一、整体口碑概况\n示例周报", "source": "rule", "model": "rule-template"}
    ar = generate_action_text("reply", analysis["pains_top"][0]["topic"], analysis, payload)
    ev = evaluate(payload, load_golden("movie"))
    md = build_markdown_report(
        analysis=analysis,
        payload=payload,
        weekly_report=wr,
        tasks=tasks,
        action_results={(analysis["pains_top"][0]["topic"], "reply"): ar},
        golden_eval=ev,
        live_eval={"labeled": 2, "total": 20, "sentiment_agreement": 100.0, "aspect_exact_agreement": 50.0},
    )
    for needle in (
        "# 影视短评 · 口碑洞察报告",
        "## 执行摘要",
        "## 一、核心结论",
        "## 二、情感分布",
        "## 三、高频主题排行",
        "## 四、负面痛点排行",
        "## 五、AI 口碑周报",
        "## 六、改进任务清单",
        "## 七、痛点应对话术与需求描述",
        "## 八、质量校验",
        "## 附录：数据来源、口径与已知局限",
        "已知局限",
        "Prompt 版本",
        "规则降级",
        "合成",
    ):
        assert needle in md, f"报告缺少：{needle}"
    assert md.index("## 执行摘要") < md.index("## 一、核心结论")  # 执行摘要位于报告首屏
    assert "首要行动" in md and "（44/99" in md  # 执行摘要含分母与行动
    assert f"{ev['sentiment_agreement']}%" in md
    # 报告中的数字必须来自统计（没有明显异常大数）
    big = [int(n) for n in re.findall(r"\b(\d{4,})\b", md)]
    assert all(n in {2026, 1980} or n >= 20261215 for n in big)


def test_cache_self_heal_list_covers_every_local_module():
    """Cloud 热进程缓存自愈：app._LOCAL_MODULES 必须覆盖根目录所有本地模块（除入口 app.py）。"""
    import ast
    from pathlib import Path

    from config import BUILD_TAG

    root = Path(__file__).resolve().parents[1]
    app_src = (root / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(app_src)
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in {"_LOCAL_MODULES", "_BUILD_TAG"}:
                values[name] = ast.literal_eval(node.value)
    local_modules = set(values["_LOCAL_MODULES"])
    expected = {p.stem for p in root.glob("*.py")} - {"app"}
    assert local_modules == expected, f"缓存自愈清单缺失/多余：{expected ^ local_modules}"
    assert values["_BUILD_TAG"] == BUILD_TAG


def test_find_unverified_numbers_accepts_equivalent_numeric_notation():
    stats = {"负面提及率(%)": 50.0, "负面率(%)": 70.0, "好评率(%)": 44.4}
    # 模型写 50% / 70%，统计里是 50.0 / 70.0 → 同一个数，不应判成编造
    assert find_unverified_numbers("负面提及率 50%，当日负面率 70%。", stats) == []
    # 真正不一致的数值仍要被拦截
    assert find_unverified_numbers("负面提及率 50.5%", stats) == ["50.5"]
    assert find_unverified_numbers("好评率 44%", stats) == ["44"]
