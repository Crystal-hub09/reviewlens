"""决策层单测：业务分级/优先级排序、L1 洞察摘要（规则 + LLM 校验）、主题抽屉与页面联动。"""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from analytics import analyze, compare_periods, default_compare_ranges, load_demo_result, overall_negative_rate
from decision import (
    build_rule_insight_brief,
    classify_business_tier,
    prioritize_pains,
    takeaway_pains,
    takeaway_sentiment,
    takeaway_themes,
    takeaway_trend,
    topic_drawer_detail,
)
from insights import generate_insight_brief


def _movie():
    payload = load_demo_result("movie")
    return payload, analyze(payload, sentiment_mode="three", top_n=10)


def test_business_tier_mapping_and_keyword_fallback():
    assert classify_business_tier("app", "稳定性闪退") == "阻断型"
    assert classify_business_tier("app", "登录注册") == "阻断型"
    assert classify_business_tier("app", "界面设计") == "体验型"
    assert classify_business_tier("app", "内容更新") == "建议型"
    assert classify_business_tier("movie", "节奏") == "体验型"
    assert classify_business_tier("movie", "故事逻辑") == "阻断型"
    assert classify_business_tier("movie", "营销预期") == "建议型"
    # 未收录在新场景标签里的主题走关键词兜底
    assert classify_business_tier("unknown", "支付失败无法使用") == "阻断型"
    assert classify_business_tier("unknown", "新增功能建议") == "建议型"
    assert classify_business_tier("unknown", "其它普通问题") == "体验型"


def test_prioritize_pains_puts_blocking_tier_first_then_score():
    analysis = {
        "meta": {"scenario": "app"},
        "pains": [
            {"topic": "性能卡顿", "group": "功能", "mentions": 30, "negative": 24, "neg_rate": 80.0, "priority_score": 216},
            {"topic": "扣费退款", "group": "账号与付费", "mentions": 2, "negative": 2, "neg_rate": 100.0, "priority_score": 140},
            {"topic": "内容更新", "group": "内容", "mentions": 12, "negative": 9, "neg_rate": 75.0, "priority_score": 136},
            {"topic": "稳定性闪退", "group": "功能", "mentions": 6, "negative": 4, "neg_rate": 66.7, "priority_score": 160},
        ],
    }
    items = prioritize_pains(analysis, {"reviews": [], "aspects": []}, "app", limit=6)
    assert [x["topic"] for x in items][:2] == ["稳定性闪退", "扣费退款"]
    assert items[0]["tier"] == "阻断型" and items[1]["tier"] == "阻断型"
    assert items[0]["priority_score"] > items[1]["priority_score"]  # 同级按优先级分
    assert [x["tier"] for x in items] == ["阻断型", "阻断型", "体验型", "建议型"]
    assert [x["rank"] for x in items] == [1, 2, 3, 4]


def test_rule_insight_brief_is_structured_and_uses_real_stats():
    payload, analysis = _movie()
    ranges = default_compare_ranges(payload)
    cmp_res = compare_periods(payload, ranges["base"], ranges["current"])
    brief = build_rule_insight_brief(
        analysis, payload, "movie", comparison=cmp_res, scope_label="当前筛选：负向"
    )
    assert 3 <= len(brief["bullets"]) <= 5
    assert brief["scope"] == "当前筛选：负向" and brief["source"] == "rule"
    assert brief["alert"] and brief["alert"]["level"] == "risk"  # 示例数据存在异常日
    tags = [b["tag"] for b in brief["bullets"]]
    assert "最高风险" in tags and "正向亮点" in tags and "业务建议" in tags
    text = " ".join(b["title"] + b["text"] for b in brief["bullets"])
    assert "44.4%" in text  # 好评率来自当前统计
    assert "99" in text
    # 没有对比结果时仍输出 3–5 条
    plain = build_rule_insight_brief(analysis, payload, "movie")
    assert 3 <= len(plain["bullets"]) <= 5 and plain["alert"] is not None
    # 空数据不崩溃
    empty = build_rule_insight_brief({"kpis": {"n_valid": 0}, "sentiment": {}, "themes": []}, {}, "movie")
    assert len(empty["bullets"]) == 1 and empty["alert"] is None


class _FakeClient:
    model = "fake-llm"

    def __init__(self, reply):
        self.reply = reply

    def complete_json(self, system, user, *, max_tokens=2048, temperature=0.0):
        return self.reply, {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


def test_generate_insight_brief_llm_validates_structure_and_numbers():
    payload, analysis = _movie()
    valid = {
        "alert": None,
        "bullets": [
            {"tag": "口碑现状", "tone": "info", "title": "好评率 44.4%", "text": "共 99 条有效评论，负面占比 27.3%。"},
            {"tag": "正向亮点", "tone": "good", "title": "演员演技获认可", "text": "演员演技正向 5 条，用户认可演技全程在线。"},
            {"tag": "业务建议", "tone": "action", "title": "优先处理台词问题", "text": "台词负面 3 条，建议制作团队核查台词交付标准。"},
        ],
    }
    res = generate_insight_brief(analysis, payload, _FakeClient(valid), scope_label="全部评论")
    assert res["source"] == "llm" and res["model"] == "fake-llm" and len(res["bullets"]) == 3

    # 编造数字 → 回退规则洞察
    bad = {"alert": None, "bullets": [dict(b) for b in valid["bullets"]]}
    bad["bullets"][0] = {"tag": "口碑现状", "tone": "info", "title": "好评率 44.4%", "text": "共 9999 条评论。"}
    res_bad = generate_insight_brief(analysis, payload, _FakeClient(bad))
    assert res_bad["source"] == "rule_fallback" and "回退" in res_bad["warning"]
    assert "9999" not in str(res_bad["bullets"])

    # 条数不足 → 回退
    res_few = generate_insight_brief(analysis, payload, _FakeClient({"alert": None, "bullets": valid["bullets"][:2]}))
    assert res_few["source"] == "rule_fallback"


def test_topic_drawer_detail_has_distribution_quotes_and_action():
    payload, analysis = _movie()
    detail = topic_drawer_detail(analysis, payload, "节奏", "movie")
    assert detail and detail["topic"] == "节奏"
    assert detail["mentions"] == detail["positive"] + detail["neutral"] + detail["negative"]
    assert detail["tier"] in ("阻断型", "体验型", "建议型")
    assert detail["action"] and detail["summary"]
    assert detail["negative_quotes"] and detail["positive_quotes"]
    assert topic_drawer_detail(analysis, payload, "不存在的主题", "movie") is None


def _app():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    return AppTest.from_file(str(app_path), default_timeout=90).run()


def test_app_insight_summary_at_top_priority_list_and_drawer():
    at = _app()
    assert len(at.exception) == 0
    md_all = [m.value for m in at.markdown]
    insight_html = [m for m in md_all if "rl-insight" in m and "智能舆情洞察摘要" in m and "<section" in m]
    kpi_html = [m for m in md_all if "rl-kpi-grid" in m and "有效评论数" in m]
    assert insight_html and kpi_html
    # L1 摘要位于 KPI 之前（阅读顺序：结论 → 指标 → 图表 → 明细）
    insight_idx = md_all.index(insight_html[0])
    kpi_idx = md_all.index(kpi_html[0])
    assert insight_idx < kpi_idx

    # L3 业务优先级列表：包含分级标签与典型原声
    pri_html = next(m for m in md_all if "rl-pri-list" in m and 'class="rl-pri-item' in m)
    assert "rl-tier" in pri_html and "体验型" in pri_html and "建议动作" in pri_html
    assert "用户原声" in pri_html
    # 阻断型「故事逻辑」应排在负面更多 / 优先级分更高的「台词」之前
    first_item = pri_html.split('class="rl-pri-item')[1]
    assert "阻断型" in first_item and "故事逻辑" in first_item and "is-top" in first_item

    # 选择主题筛选 → 自动打开右侧抽屉；收起按钮可关闭
    at.get_by_key("dash_topic").set_value("节奏").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert 'class="rl-drawer-title"' in md and "核心观点" in md and "建议动作" in md
    assert any(b.key == "drawer_close" for b in at.button)
    at.get_by_key("drawer_close").click().run()
    assert len(at.exception) == 0
    md_after = " ".join(m.value for m in at.markdown)
    assert 'class="rl-drawer-title"' not in md_after
    # 清除筛选也能收起抽屉
    at.get_by_key("dash_topic").set_value("节奏").run()
    at.get_by_key("chip_clear_all").click().run()
    assert len(at.exception) == 0
    assert 'class="rl-drawer-title"' not in " ".join(m.value for m in at.markdown)


def test_app_insight_scope_follows_filters():
    at = _app()
    at.get_by_key("dash_sentiment").set_value("负向").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "当前筛选：负向" in md
    at.get_by_key("dash_keyword").set_value("节奏").run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "当前筛选：负向 · 关键词「节奏」" in md


def test_chart_takeaways_are_data_driven_and_cite_denominators():
    payload, analysis = _movie()
    pri = prioritize_pains(analysis, payload, "movie", limit=6)
    base = overall_negative_rate(analysis["sentiment"])
    assert base == 27.3

    s = takeaway_sentiment(analysis["sentiment"])
    assert "44.4%（44 条）" in s and "中性评论单列" in s
    assert "27.3%（27 条）" in s

    t = takeaway_themes(analysis["themes_top"], pri)
    assert "故事逻辑（18 条）" in t and "负面痛点第一也是故事逻辑" in t

    p = takeaway_pains(pri, base)
    assert "故事逻辑" in p and "50.0%（9/18）" in p and "高于整体基线 27.3%" in p

    tr = takeaway_trend(analysis["trend"], base)
    assert "异常日" in tr and "整体负面率 27.3%" in tr

    # 空数据不崩溃
    assert takeaway_sentiment({}) == ""
    assert takeaway_themes([], []) == ""
    assert takeaway_pains([], base) == ""
    assert takeaway_trend({"available": False, "reason": "无时间字段"}) == "无时间字段"


# ---------------------------------------------------------------------------
# v1.3.7：洞察摘要异步生成，首屏不再被大模型调用阻塞
# ---------------------------------------------------------------------------
def test_async_brief_runner_offloads_and_caps_concurrency():
    import threading
    import time

    from insights import AsyncBriefRunner

    runner = AsyncBriefRunner(max_running=1, ttl=60)
    gate = threading.Event()
    entered = threading.Event()

    def work():
        entered.set()
        gate.wait(3.0)
        return {"source": "llm", "bullets": []}

    t0 = time.perf_counter()
    assert runner.start("k1", work) is True
    assert time.perf_counter() - t0 < 0.2  # start 立即返回，不等后台任务
    assert runner.poll("k1")[0] == "running"
    assert runner.start("k1", work) is False  # 同 key 不重复启动
    assert runner.start("k2", work) is False  # 并发已满不排队
    assert entered.wait(1.0)
    gate.set()
    status, value, err = "running", None, ""
    deadline = time.time() + 2.0
    while time.time() < deadline:
        status, value, err = runner.poll("k1")
        if status == "done":
            break
        time.sleep(0.02)
    assert status == "done" and value and value["source"] == "llm" and err == ""

    # 后台任务抛异常 → 记录为错误结果，不向外抛
    runner2 = AsyncBriefRunner(max_running=2, ttl=60)

    def boom():
        raise RuntimeError("boom")

    assert runner2.start("bad", boom) is True
    status, value, err = "running", None, ""
    deadline = time.time() + 2.0
    while time.time() < deadline:
        status, value, err = runner2.poll("bad")
        if status == "done":
            break
        time.sleep(0.02)
    assert status == "done" and value is None and "boom" in err
    assert runner2.poll("missing") == ("missing", None, "")


def test_insight_brief_html_pending_marker():
    import ui

    brief = {
        "scope": "全部评论",
        "source": "rule",
        "model": "rule-template",
        "warning": "",
        "_pending": True,
        "alert": None,
        "bullets": [{"tag": "口碑现状", "tone": "info", "title": "整体口碑承压", "text": "说明"}],
    }
    html = ui.insight_brief_html(brief)
    assert "规则引擎 · 大模型解读生成中" in html
    assert "rl-insight-scope-pending" in html
    assert "自动替换" in html
    # 完成态不再出现生成中标记
    done = ui.insight_brief_html({**brief, "_pending": False, "source": "llm"})
    assert "大模型生成" in done and "生成中" not in done


def test_app_insight_brief_first_paint_is_not_blocked(monkeypatch):
    import threading
    import time
    from pathlib import Path

    import streamlit as st

    import insights

    gate = threading.Event()
    entered = threading.Event()

    def slow_brief(analysis, payload, client=None, *, comparison=None, scope_label="全部评论"):
        entered.set()
        gate.wait(10.0)
        return {
            "scope": scope_label,
            "source": "llm",
            "model": "fake-model",
            "warning": "",
            "alert": None,
            "bullets": [
                {"tag": "测试", "tone": "info", "title": "大模型洞察已返回", "text": "来自后台线程的摘要。"}
            ],
        }

    monkeypatch.setattr(insights, "generate_insight_brief", slow_brief)
    monkeypatch.setenv("LLM_API_KEY", "sk-test-fake")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    st.cache_resource.clear()

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=30).run()
    assert len(at.exception) == 0
    assert entered.wait(2.0)  # 后台任务已启动

    def _brief_html() -> str:
        return " ".join(
            m.value for m in at.markdown if "rl-insight" in m.value and "智能舆情洞察摘要" in m.value
        )

    md = _brief_html()
    # 首屏先给规则版 + 生成中标记，不等慢速大模型返回
    assert "规则引擎 · 大模型解读生成中" in md
    assert "大模型洞察已返回" not in md

    gate.set()
    text = md
    for _ in range(40):
        time.sleep(0.1)
        at.run()
        text = _brief_html()
        if "大模型洞察已返回" in text:
            break
    assert len(at.exception) == 0
    assert "大模型洞察已返回" in text and "大模型生成" in text
    assert "生成中" not in text
