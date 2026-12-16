"""界面层纯函数测试：HTML 转义与证据高亮、摘要表结构、原文卡片、KPI 卡片与 Excel 导出。"""

from __future__ import annotations

from io import BytesIO

import pandas as pd
from openpyxl import load_workbook

import ui
from export import excel_bytes


def test_highlight_evidence_escapes_html_and_marks_fragments():
    content = '<script>alert("x")</script> 节奏慢，但演员在线'
    out = ui.highlight_evidence(content, ["<script>", "节奏慢"])
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
    assert '<mark class="rl-mark">&lt;script&gt;</mark>' in out
    assert '<mark class="rl-mark">节奏慢</mark>' in out
    assert "演员在线" in out


def test_highlight_evidence_ignores_empty_and_duplicate_fragments():
    out = ui.highlight_evidence("整体不错", ["", None, "不错", "不错"])
    assert out.count('<mark class="rl-mark">不错</mark>') == 1


def test_summary_table_has_sortable_headers_resizers_and_inline_details():
    rows = [
        {
            "topic": "<img src=x onerror=alert(1)>",
            "group": "剧情",
            "senti_label": "负向",
            "senti_cls": "neg",
            "summary": "a & b <b>",
            "mentions": 3,
            "negative": 2,
        }
    ]
    snippets = {
        rows[0]["topic"]: [
            {
                "review_id": "R1",
                "date": "2026-12-01",
                "senti_key": "negative",
                "senti_label": "负向",
                "content_html": "原文 & 证据",
                "copy_text": '含"引号"与\n换行',
            }
        ]
    }
    html = ui.summary_table_html(rows, snippets, selected_topic=rows[0]["topic"])
    assert "<img" not in html
    assert 'data-sort="mentions"' in html and 'data-sort="negative"' in html
    assert html.count('class="rl-resizer"') == 6  # 6 列表头均可拖拽调宽
    assert 'class="rl-detail-row" data-detail-for="r0" hidden' in html
    assert "is-active" in html  # 当前主题筛选行高亮
    assert "data-copy=\"含&quot;引号&quot;与\n换行\"" in html
    assert "复制原文" in html


def test_review_card_escapes_content_and_provides_copy_button():
    content = '节奏慢 & 演技好 <img src=x onerror=alert(1)>'
    card = ui.review_card_html(
        {
            "review_id": "M001",
            "date": "2026-12-01",
            "content": content,
            "overall_sentiment": "positive",
            "confidence": 0.8,
            "summary": "整体不错 <b>",
        },
        [
            {
                "aspect": "节奏",
                "sentiment": "negative",
                "urgency": "medium",
                "confidence": 0.45,
                "evidence": "节奏慢",
            }
        ],
    )
    assert "<img" not in card
    assert "节奏慢 &amp; 演技好" in card
    assert '<mark class="rl-mark">节奏慢</mark>' in card
    assert 'data-copy="节奏慢 &amp; 演技好 &lt;img src=x onerror=alert(1)&gt;"' in card
    assert "复制原文" in card and "AI 整体判定：正向" in card


def test_kpi_grid_renders_clickable_scroll_targets():
    html = ui.kpi_grid_html(
        [
            {"label": "有效评论数", "value": "66", "unit": "条", "sub": "原始 66 条", "target": "sec_drilldown"},
            {
                "label": "整体好评率",
                "value": "45.5%",
                "sub": "正向 / 有效评论数",
                "delta_html": '<span class="rl-kpi-delta up">▲ 1.0pp</span>',
                "target": "sec_sentiment",
            },
        ]
    )
    assert html.count('class="rl-kpi"') == 2
    assert 'data-scroll="sec_drilldown"' in html and 'data-scroll="sec_sentiment"' in html
    assert "查看详情" in html and 'class="rl-kpi-delta up"' in html


def test_empty_state_is_weak_placeholder():
    html = ui.empty_state_html("环比未计算", "样本不足")
    assert "rl-empty" in html and "<svg" in html
    assert "环比未计算（样本不足）" in html


def test_excel_bytes_roundtrip_has_two_sheets():
    df = pd.DataFrame(
        [
            {"评论ID": "A1", "原文": "体验很好", "AI情感": "正向"},
            {"评论ID": "A2", "原文": "物流太慢", "AI情感": "负向"},
        ]
    )
    data = excel_bytes(df, {"场景": "测试场景", "命中评论数": 2})
    wb = load_workbook(BytesIO(data))
    assert wb.sheetnames == ["筛选结果", "筛选说明"]
    ws = wb["筛选结果"]
    assert ws["A1"].value == "评论ID"
    assert ws["A2"].value == "A1" and ws["B3"].value == "物流太慢"
    notes = wb["筛选说明"]
    assert notes["A2"].value == "场景" and notes["B2"].value == "测试场景"


def test_highlight_text_marks_keywords_without_breaking_escape():
    content = '节奏慢，<b>节奏</b>还行 & 台词好'
    out = ui.highlight_text(content, ["节奏慢"], ["节奏", "台词"])
    assert "&lt;b&gt;" in out and "<b>" not in out
    assert '<mark class="rl-mark">节奏慢</mark>' in out
    assert '<mark class="rl-kw">节奏</mark>' in out
    assert '<mark class="rl-kw">台词</mark>' in out and "&amp;" in out


def test_review_card_supports_keyword_and_calibration_badges():
    card = ui.review_card_html(
        {
            "review_id": "M001",
            "date": "2026-12-01",
            "content": "节奏紧凑但结尾仓促",
            "overall_sentiment": "negative",
            "confidence": 1.0,
            "summary": "节奏问题",
            "calibrated": True,
        },
        [{"aspect": "节奏", "sentiment": "negative", "urgency": "low", "confidence": 1.0, "manual": True}],
        keywords=["节奏"],
    )
    assert "已人工校准" in card
    assert '<mark class="rl-kw">节奏</mark>' in card
    assert 'class="rl-manual"' in card
    assert "rl-mark" not in card  # 人工校准的方面无证据片段，仅关键词高亮


def test_period_compare_html_renders_verdict_metrics_and_empty_state():
    cmp = {
        "available": True,
        "base": {"start": "2026-11-24", "end": "2026-11-30", "n": 30, "good_rate": 53.3, "neg_rate": 13.3, "negative": 4},
        "current": {"start": "2026-12-01", "end": "2026-12-07", "n": 36, "good_rate": 38.9, "neg_rate": 36.1, "negative": 13},
        "delta_good_pp": -14.4,
        "delta_neg_pp": 22.8,
        "delta_negative": 9,
        "verdict": "走弱",
        "top_worsen": [{"topic": "故事逻辑", "delta_negative": 3}],
        "top_improve": [{"topic": "化妆造型", "delta_negative": -1}],
    }
    html = ui.period_compare_html(cmp)
    assert "口碑走弱" in html and "rl-cmp-pill bad" in html
    assert "53.3%" in html and "38.9%" in html
    assert "-14.4pp" in html and "+22.8pp" in html
    assert "负面增加" in html and "故事逻辑" in html and "化妆造型" in html
    empty = ui.period_compare_html({"available": False, "reason": "所选区间内没有评论数据"})
    assert "rl-empty" in empty and "所选区间内没有评论数据" in empty


def test_chart_takeaway_html_escapes_and_priority_list_has_denominators():
    html = ui.chart_takeaway_html("负面 <script> 50%")
    assert "rl-takeaway" in html and "&lt;script&gt;" in html and "<script>" not in html
    assert ui.chart_takeaway_html("") == ""

    items = [
        {
            "topic": "故事逻辑",
            "tier": "阻断型",
            "mentions": 18,
            "negative": 9,
            "neg_rate": 50.0,
            "priority_score": 96,
            "quotes": [],
            "action": "复盘该主题的高频差评原句",
        }
    ]
    out = ui.priority_list_html(items, baseline_rate=27.3)
    assert "负面提及率 50.0%（9/18）" in out
    assert "高于基线 +22.7pp" in out
