"""Day 3 单测：指标口径（KPI/主题/环比/异常/优先级分/提效）与页面主链路交互。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from analytics import (
    analyze,
    compare_periods,
    default_compare_ranges,
    filter_payload,
    format_seconds,
    load_demo_result,
    match_keyword,
    overall_negative_rate,
    payload_date_bounds,
)
from cleaning import clean_reviews, load_demo_reviews

DEMO_MAPPING = {"content": "content", "date": "date", "rating": "rating", "likes": "likes", "review_id": "review_id"}


def _movie_analysis(mode="three", top_n=10):
    return analyze(load_demo_result("movie"), sentiment_mode=mode, top_n=top_n)


def test_sentiment_rates_three_and_two_class():
    three = _movie_analysis("three")
    k = three["kpis"]
    assert k["n_valid"] == 99
    assert k["positive"] + k["neutral"] + k["negative"] == 99
    assert k["good_rate"] == round(k["positive"] / 99 * 100, 1)
    assert three["sentiment"]["labels"] == ["正向", "中性", "负向"]

    two = _movie_analysis("two")
    k2 = two["kpis"]
    assert k2["good_count"] == k2["positive"] + k2["neutral"]
    assert k2["good_rate"] == round((k2["positive"] + k2["neutral"]) / 99 * 100, 1)
    assert two["sentiment"]["labels"] == ["好评", "差评"]
    assert two["sentiment"]["counts"][0] + two["sentiment"]["counts"][1] == 99


def test_theme_counts_are_distinct_reviews_and_top_n_is_truncation_only():
    a10 = _movie_analysis("three", top_n=10)
    a5 = _movie_analysis("three", top_n=5)
    assert len(a10["themes"]) == len(a5["themes"])
    assert len(a10["themes_top"]) == 10
    assert len(a5["themes_top"]) == 5
    # 提及数按去重评论计数，且不超过有效评论数
    payload = load_demo_result("movie")
    for theme in a10["themes"]:
        assert theme["mentions"] == len(set(theme["mentions_ids"]))
        assert theme["mentions"] <= 99
        assert theme["positive"] + theme["neutral"] + theme["negative"] == theme["mentions"]
    # 排序：提及数降序
    mentions = [t["mentions"] for t in a10["themes_top"]]
    assert mentions == sorted(mentions, reverse=True)
    # 痛点排序：负面条数降序
    negs = [t["negative"] for t in a10["pains_top"]]
    assert negs == sorted(negs, reverse=True)
    # 一致性：提及数之和 = 方面记录数（无重复标签）
    assert sum(t["mentions"] for t in a10["themes"]) == len(payload["aspects"])


def test_priority_score_formula():
    payload = load_demo_result("movie")
    a = _movie_analysis()
    weights = {"high": 100, "medium": 50, "low": 10}
    for theme in a["themes"]:
        neg_urg = [x["urgency"] for x in payload["aspects"] if x["aspect"] == theme["topic"] and x["sentiment"] == "negative"]
        weight = max((weights[u] for u in neg_urg), default=0)
        expected = round(weight + min(theme["negative"], 10) * 4 + (theme["negative"] / theme["mentions"]) * 20)
        assert theme["priority_score"] == expected
    # 任务按优先级分降序
    from insights import build_tasks

    tasks = build_tasks(a, payload)
    scores = [t["priority_score"] for t in tasks]
    assert scores == sorted(scores, reverse=True)
    assert all(t["priority"] in {"P0", "P1", "P2"} for t in tasks)


def test_anomaly_detection_flags_movie_spike_days():
    a = _movie_analysis()
    dates = [x["date"] for x in a["trend"]["anomalies"]]
    assert "2026-12-03" in dates
    for x in a["trend"]["anomalies"]:
        assert x["z"] >= 2 and x["rise_pp"] >= 10 and x["total"] >= 5
    flagged = [d["date"] for d in a["trend"]["days"] if d["is_anomaly"]]
    assert flagged == dates
    # 电商示例没有显著异常
    ecom = analyze(load_demo_result("ecommerce"))
    assert ecom["trend"]["anomalies"] == []
    assert "未检测到显著异常" in ecom["trend"]["anomaly_note"]


def test_anomaly_skipped_when_span_too_short():
    payload = {
        "meta": {"scenario": "movie", "n_raw": 4},
        "reviews": [
            {"review_id": f"R{i}", "content": "x", "date": d, "overall_sentiment": s, "confidence": 0.5}
            for i, (d, s) in enumerate(
                [("2026-12-01", "negative"), ("2026-12-01", "positive"), ("2026-12-02", "negative"), ("2026-12-03", "positive")]
            )
        ],
        "aspects": [],
        "failed": [],
    }
    a = analyze(payload)
    assert a["trend"]["anomalies"] == []
    assert "不足 14 天" in a["trend"]["anomaly_note"]


def test_qoq_requires_thirty_per_half():
    movie = _movie_analysis()
    assert movie["qoq"]["available"] is True
    assert movie["qoq"]["n_before"] >= 30 and movie["qoq"]["n_after"] >= 30
    # 三个场景示例均已扩到 99 条，前后半段各 ≥ 30，环比均可用
    for key in ("ecommerce", "app"):
        a = analyze(load_demo_result(key))
        assert a["qoq"]["available"] is True
    # 不足 60 条（每半段 < 30）仍应不可用：用真实示例切出前 40 条
    small = dict(load_demo_result("movie"))
    small["reviews"] = load_demo_result("movie")["reviews"][:40]
    s = analyze(small)
    assert s["qoq"]["available"] is False
    assert "不足" in s["qoq"]["reason"] or "需" in s["qoq"]["reason"]


def test_efficiency_uses_thirty_seconds_per_review():
    a = _movie_analysis()
    eff = a["kpis"]["efficiency"]
    assert eff["n"] == 99
    assert eff["manual_seconds"] == 99 * 30
    assert eff["actual_seconds"] >= 0.01
    assert eff["multiple"] == round(eff["manual_seconds"] / eff["actual_seconds"], 1)
    assert format_seconds(1980) == "33 分 0 秒"
    assert format_seconds(1.06) == "1.06 秒"


def test_analyze_handles_empty_payload_gracefully():
    a = analyze({"meta": {"scenario": "movie"}, "reviews": [], "aspects": [], "failed": []})
    assert a["kpis"]["n_valid"] == 0
    assert a["kpis"]["good_rate"] == 0.0
    assert a["kpis"]["top_theme"] is None and a["kpis"]["top_pain"] is None
    assert a["trend"]["available"] is False
    assert a["qoq"]["available"] is False


def test_missing_dates_hides_trend_but_keeps_other_metrics():
    payload = load_demo_result("movie")
    for r in payload["reviews"]:
        r["date"] = ""
    a = analyze(payload)
    assert a["trend"]["available"] is False
    assert "时间" in a["trend"]["reason"]
    assert a["qoq"]["available"] is False
    assert a["kpis"]["n_valid"] == 99


# ---------------------------------------------------------------------------
# 页面主链路（AppTest，无网络、无 Key → 规则模式）
# ---------------------------------------------------------------------------
def _app():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    return AppTest.from_file(str(app_path), default_timeout=90).run()


def _kpi_html(at) -> str:
    return next(m.value for m in at.markdown if "rl-kpi-grid" in m.value and "有效评论数" in m.value)


def _summary_topics(at) -> list[str]:
    import re

    md = " ".join(m.value for m in at.markdown)
    return re.findall(r'data-topic="([^"]+)"', md)


def test_app_dashboard_has_four_charts_and_drilldown():
    at = _app()
    assert len(at.exception) == 0
    assert len(at.get("plotly_chart")) == 4
    tab_labels = [t.label for t in at.tabs]
    assert tab_labels[:2] == ["故事逻辑", "画面特效"] and len(tab_labels) >= 5  # 原文依据横向主题页签
    assert any("异常预警" in w.value for w in at.warning)
    assert at.get_by_key("dash_sentiment").value == "全部"
    assert at.get_by_key("dash_topic").value == "全部主题"
    assert len(_summary_topics(at)) == 10  # 高频观点摘要表（纯前端交互 HTML）
    kpi = _kpi_html(at)
    assert '有效评论数</span><span class="rl-kpi-value">99<small>条</small>' in kpi
    assert 'data-scroll="sec_sentiment"' in kpi and 'data-scroll="sec_drilldown"' in kpi
    down_keys = [getattr(d, "key", None) for d in at.get("download_button")]
    assert "dl_filtered_csv" in down_keys and "dl_filtered_xlsx" in down_keys


def test_app_global_filters_link_tables_and_tabs():
    at = _app()
    topics_all = _summary_topics(at)
    assert len(topics_all) == 10

    # 1) 分段控件按情感筛选：命中数、摘要表与图表范围联动
    at.get_by_key("dash_sentiment").set_value("负向").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "命中 <b>27</b> / 99 条" in md
    assert [b.label for b in at.button if b.key == "chip_remove_senti"] == ["情感：负向 ✕"]
    assert _summary_topics(at) != topics_all

    # 2) 环形图下方色块图例：再次点击已选中的「负向」取消筛选
    at.get_by_key("pie_leg_negative").click().run()
    assert len(at.exception) == 0
    assert at.get_by_key("dash_sentiment").value == "全部"
    assert not [b for b in at.button if b.key == "chip_remove_senti"]

    # 3) 主题筛选：摘要表只剩该主题一行，原文页签自动切到该主题
    at.get_by_key("dash_topic").set_value("故事逻辑").run()
    assert len(at.exception) == 0
    assert _summary_topics(at) == ["故事逻辑"]
    assert at.session_state["drill_tabs"] == "故事逻辑"
    assert [b.label for b in at.button if b.key == "chip_remove_topic"] == ["主题：故事逻辑 ✕"]
    md = " ".join(m.value for m in at.markdown)
    assert "命中 <b>18</b> / 99 条" in md

    # 4) 一键清除全部筛选
    at.get_by_key("chip_clear_all").click().run()
    assert len(at.exception) == 0
    assert at.get_by_key("dash_sentiment").value == "全部"
    assert at.get_by_key("dash_topic").value == "全部主题"
    assert not [b for b in at.button if b.key and b.key.startswith("chip_")]
    assert len(_summary_topics(at)) == 10


def test_app_mode_banner_can_dismiss_and_returns_on_config_change():
    at = _app()
    # v1.3.3：示例状态条改用自定义 HTML 承载，身份文案为「当前看的不是你的评论」
    def _demo_notice(at):
        return [m.value for m in at.markdown if "当前看的不是你的评论" in m.value]

    assert _demo_notice(at)
    at.get_by_key("dismiss_mode_banner").click().run()
    assert len(at.exception) == 0
    assert not _demo_notice(at)
    # 切换侧栏配置后提示重新出现
    [r for r in at.radio if r.label == "情感分类粒度"][0].set_value("二分类（好评 / 差评）").run()
    assert len(at.exception) == 0
    assert _demo_notice(at)


def test_app_navigation_all_pages_render():
    at = _app()
    for page in ("数据导入", "溯源质检", "AI 行动中心", "核心看板"):
        # 每次重新获取控件引用：AppTest 的旧节点引用在页面切换后可能指向已清理的控件状态
        [r for r in at.radio if r.label == "页面导航"][0].set_value(page).run()
        assert len(at.exception) == 0, f"{page} 渲染异常"


def test_app_import_cta_jumps_to_data_tab_with_upload_guide():
    at = _app()
    [b for b in at.button if b.label == "导入我的数据"][0].click().run()
    assert len(at.exception) == 0
    assert [r for r in at.radio if r.label == "页面导航"][0].value == "数据导入"
    md = " ".join(m.value for m in at.markdown)
    assert "上传你的评论数据" in md
    assert "当前看板：示例数据 · 99 条" in md
    assert "字段映射" in md and "已自动匹配 5 / 5" in md
    assert "清洗检查" in md and "99 条全部有效" in md
    assert any(b.label.startswith("开始分析（") for b in at.button)
    assert any("模板" in d.label for d in at.get("download_button"))


def test_app_run_analysis_from_data_tab_jumps_to_dashboard():
    at = _app()
    [r for r in at.radio if r.label == "页面导航"][0].set_value("数据导入").run()
    [b for b in at.button if b.label.startswith("开始分析（")][0].click().run()
    assert len(at.exception) == 0
    assert [r for r in at.radio if r.label == "页面导航"][0].value == "核心看板"
    assert any("规则降级" in w.value for w in at.warning)
    assert any("已重新分析示例数据" in w.value for w in at.success)
    assert '有效评论数</span><span class="rl-kpi-value">99<small>条</small>' in _kpi_html(at)


def test_app_data_tab_pending_import_requires_confirm_and_can_cancel():
    at = _app()
    [r for r in at.radio if r.label == "页面导航"][0].set_value("数据导入").run()
    [b for b in at.button if b.key == "import_paste_toggle"][0].click().run()
    assert len(at.exception) == 0
    at.text_area[0].set_value("第一条评论很好\n第二条评论一般").run()
    [b for b in at.button if b.key == "btn_import_paste"][0].click().run()
    assert len(at.exception) == 0
    # 粘贴后只进入「待分析」态：旧分析结果被清空、看板尚未切换，需再点「开始分析」才生效
    assert at.session_state["source"] == "paste"
    assert at.session_state["result_payload"] is None
    md = " ".join(m.value for m in at.markdown)
    assert "待分析 · 尚未替换看板" in md
    assert "待分析数据" in md and "粘贴文本 · 2 条" in md
    assert any(b.label == "取消" for b in at.button)
    assert any(b.label == "开始分析（2 条）" for b in at.button)
    # 取消：丢弃待分析数据并回到示例数据看板
    [b for b in at.button if b.key == "import_cancel"][0].click().run()
    assert len(at.exception) == 0
    assert [r for r in at.radio if r.label == "页面导航"][0].value == "核心看板"
    assert at.session_state["source"] == "demo"
    assert at.session_state["result_payload"] is not None


def test_app_data_tab_missing_required_column_disables_run():
    at = _app()
    [r for r in at.radio if r.label == "页面导航"][0].set_value("数据导入").run()
    [s for s in at.selectbox if s.label == "评论内容 *"][0].set_value("（不使用）").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "缺少必填「评论内容」" in md
    assert "请先补全必填字段「评论内容」" in md
    run_btns = [b for b in at.button if b.key == "import_run_btn"]
    assert run_btns and all(b.disabled for b in run_btns)


def test_app_param_switches_take_effect_without_llm():
    at = _app()
    [r for r in at.radio if r.label == "情感分类粒度"][0].set_value("二分类（好评 / 差评）").run()
    assert len(at.exception) == 0
    assert '整体好评率</span><span class="rl-kpi-value">72.7%' in _kpi_html(at)  # (44+28)/99
    # 二分类下环形图图例与筛选项切换为 好评 / 差评
    legend_labels = [b.label for b in at.button if b.key and b.key.startswith("pie_leg_")]
    assert legend_labels == ["好评 72 条 · 72.7%", "差评 27 条 · 27.3%"]

    [s for s in at.selectbox if s.label == "主题展示数量"][0].set_value("5").run()
    assert len(at.exception) == 0
    titles = [m.value for m in at.markdown if "主题提及量排行" in m.value]
    assert any("TOP 5" in t for t in titles)
    assert len(at.tabs) == 5


def test_app_weekly_report_and_markdown_export_work():
    at = _app()
    [r for r in at.radio if r.label == "页面导航"][0].set_value("AI 行动中心").run()
    [b for b in at.button if b.label == "一键生成口碑周报"][0].click().run()
    assert len(at.exception) == 0
    assert any("整体口碑概况" in m.value for m in at.markdown)
    labels = [d.label for d in at.get("download_button")]
    assert "下载完整 Markdown 报告" in labels


def test_filter_payload_keyword_multi_token_and_sentiment():
    payload = load_demo_result("movie")
    assert len(filter_payload(payload, sentiment_label="负向")["reviews"]) == 27
    token = "节奏"
    hits = filter_payload(payload, keyword=token)
    expected_ids = {str(r["review_id"]) for r in payload["reviews"] if match_keyword(str(r["content"]), token)}
    assert expected_ids and expected_ids < {str(r["review_id"]) for r in payload["reviews"]}
    assert {str(r["review_id"]) for r in hits["reviews"]} == expected_ids
    assert all(str(a["review_id"]) in expected_ids for a in hits["aspects"])

    # 多关键词空格分隔 = 同时包含（AND）
    and_hits = filter_payload(payload, keyword="节奏 紧凑")
    assert and_hits["reviews"]
    assert all("节奏" in r["content"] and "紧凑" in r["content"] for r in and_hits["reviews"])

    # 关键词 + 情感叠加
    combined = filter_payload(payload, sentiment_label="负向", keyword=token)
    assert combined["reviews"]
    assert all(r["overall_sentiment"] == "negative" and token in r["content"] for r in combined["reviews"])

    # 无命中返回空评论与空 aspects，且大小写不敏感
    none = filter_payload(payload, keyword="绝对不存在的词xyz")
    assert none["reviews"] == [] and none["aspects"] == []
    assert match_keyword("Great Quality", "great quality") and match_keyword("Great Quality", "QUALITY")
    assert not match_keyword("Great", "xyz")


def test_filter_payload_date_range_normalized_and_combined():
    payload = load_demo_result("movie")
    dates = sorted({str(r["date"]) for r in payload["reviews"] if r.get("date")})
    bounds = payload_date_bounds(payload)
    assert bounds == (date.fromisoformat(dates[0]), date.fromisoformat(dates[-1]))
    subset = filter_payload(payload, date_range=(dates[0], dates[0]))
    assert subset["reviews"] and all(r["date"] == dates[0] for r in subset["reviews"])
    kept_ids = {str(r["review_id"]) for r in subset["reviews"]}
    assert all(str(a["review_id"]) in kept_ids for a in subset["aspects"])
    # 起止反序也会自动归一
    swapped = filter_payload(payload, date_range=(dates[2], dates[0]))
    assert len(swapped["reviews"]) == sum(1 for r in payload["reviews"] if dates[0] <= str(r.get("date")) <= dates[2])
    # 非法日期范围视为未启用
    bad = filter_payload(payload, date_range=("bad", "2026-12-01"))
    assert len(bad["reviews"]) == 99
    # 日期 + 情感 + 关键词叠加
    combo = filter_payload(payload, sentiment_label="正向", date_range=(dates[0], dates[3]), keyword="节奏")
    for r in combo["reviews"]:
        assert r["overall_sentiment"] == "positive"
        assert dates[0] <= str(r["date"]) <= dates[3]
        assert "节奏" in r["content"]


def test_compare_periods_verdict_and_theme_deltas():
    payload = load_demo_result("movie")
    ranges = default_compare_ranges(payload)
    assert ranges is not None
    assert ranges["current"][0] > ranges["base"][1]  # 默认当前期紧接基准期之后
    cmp = compare_periods(payload, ranges["base"], ranges["current"])
    assert cmp["available"] is True
    assert cmp["base"]["n"] > 0 and cmp["current"]["n"] > 0
    assert cmp["base"]["n"] + cmp["current"]["n"] <= 99
    assert cmp["delta_good_pp"] == round(cmp["current"]["good_rate"] - cmp["base"]["good_rate"], 1)
    assert cmp["delta_neg_pp"] == round(cmp["current"]["neg_rate"] - cmp["base"]["neg_rate"], 1)
    assert cmp["verdict"] in ("改善", "走弱", "基本持平")
    assert cmp["verdict"] in cmp["verdict_text"] and "当前期" in cmp["verdict_text"]
    assert all(r["delta_negative"] > 0 for r in cmp["top_worsen"])
    assert all(r["delta_negative"] < 0 for r in cmp["top_improve"])
    # 二分类口径：好评 = 正向 + 中性
    two = compare_periods(payload, ranges["base"], ranges["current"], sentiment_mode="two")
    assert two["current"]["good_count"] == two["current"]["positive"] + two["current"]["neutral"]
    assert two["current"]["good_rate"] >= cmp["current"]["good_rate"]
    # 空区间 / 非法参数
    empty = compare_periods(payload, ("2025-01-01", "2025-01-02"), ("2026-12-01", "2026-12-07"))
    assert empty["available"] is False and "没有评论数据" in empty["reason"]
    assert compare_periods(payload, None, ranges["current"])["available"] is False


def test_app_keyword_search_links_scope_and_highlights():
    payload = load_demo_result("movie")
    expected = sum(1 for r in payload["reviews"] if match_keyword(str(r["content"]), "节奏"))
    assert 0 < expected < 99
    at = _app()
    at.get_by_key("dash_keyword").set_value("节奏").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert f"命中 <b>{expected}</b> / 99 条" in md
    assert [b.label for b in at.button if b.key == "chip_remove_keyword"] == ["关键词：节奏 ✕"]
    assert '<mark class="rl-kw">节奏</mark>' in md

    # 多关键词无命中 → 空状态；清除后恢复
    at.get_by_key("dash_keyword").set_value("节奏 不存在的词xyz").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "当前筛选条件下没有命中评论" in md
    assert any(b.key == "empty_clear_all" for b in at.button)
    at.get_by_key("empty_clear_all").click().run()
    assert len(at.exception) == 0
    assert at.get_by_key("dash_keyword").value == ""
    md = " ".join(m.value for m in at.markdown)
    assert "命中 <b>99</b> / 99 条" in md

    # 筛选标签单独移除关键词
    at.get_by_key("dash_keyword").set_value("节奏").run()
    at.get_by_key("chip_remove_keyword").click().run()
    assert len(at.exception) == 0
    assert at.get_by_key("dash_keyword").value == ""
    md = " ".join(m.value for m in at.markdown)
    assert "命中 <b>99</b> / 99 条" in md


def test_app_date_range_filter_and_period_compare():
    payload = load_demo_result("movie")
    dates = sorted({str(r["date"]) for r in payload["reviews"] if r.get("date")})
    d0, d2 = date.fromisoformat(dates[0]), date.fromisoformat(dates[2])
    expected = sum(1 for r in payload["reviews"] if dates[0] <= str(r.get("date")) <= dates[2])
    at = _app()
    md = " ".join(m.value for m in at.markdown)
    assert "周期对比" in md and "口碑" in md
    assert [d.label for d in at.get("date_input")] == ["时间范围", "当前期", "基准期"]

    at.get_by_key("dash_date_range").set_value((d0, d2)).run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert f"命中 <b>{expected}</b> / 99 条" in md
    chip_labels = [b.label for b in at.button if b.key == "chip_remove_date"]
    assert len(chip_labels) == 1 and chip_labels[0].startswith("时间：") and chip_labels[0].endswith("✕")
    assert any("当前筛选口径" in c.value for c in at.caption)

    at.get_by_key("chip_remove_date").click().run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "命中 <b>99</b> / 99 条" in md
    assert not [b for b in at.button if b.key == "chip_remove_date"]


def test_overall_negative_rate_reads_three_and_two_class():
    assert overall_negative_rate(_movie_analysis("three")["sentiment"]) == 27.3
    assert overall_negative_rate(_movie_analysis("two")["sentiment"]) == 27.3
    assert overall_negative_rate({"labels": [], "pcts": []}) == 0.0
