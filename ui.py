"""界面展示层：全局样式、卡片 / 表格 / 原文卡片 HTML 与少量父页面交互脚本。

这里只负责「怎么展示」，所有统计口径都在 analytics / evaluation / insights 中。
约定：
- 所有用户 / 模型生成文本输出到 HTML 前必须经过 ``esc`` 转义；
- 表格、原文卡片等交互优先用纯前端（排序、展开、收起、复制、列宽拖拽），
  避免每次点击都整页 rerun；需要改变 Streamlit 状态的筛选则走原生控件；
- 父页面脚本通过零高度 iframe 注入，只绑定一次事件委托，Streamlit 重跑后仍生效。
"""

from __future__ import annotations

import html
import re
from typing import Any

import streamlit as st

import streamlit.components.v1 as components

SENT_CLS = {"positive": "pos", "neutral": "neu", "negative": "neg", "good": "pos", "bad": "neg"}
SENT_CN = {"positive": "正向", "neutral": "中性", "negative": "负向", "good": "好评", "bad": "差评"}


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def highlight_text(
    content: str,
    evidences: list[str] | None = None,
    keywords: list[str] | None = None,
) -> str:
    """原文单次扫描高亮：证据片段 → 黄色 rl-mark；搜索关键词 → 蓝色 rl-kw。

    先按原文匹配位置切分，再逐段转义后拼接，避免 HTML 注入与标签被关键词破坏；
    多个片段重叠时优先匹配更长者。
    """
    text = str(content or "")
    ev_list = sorted({str(e).strip() for e in (evidences or []) if str(e).strip()}, key=len, reverse=True)
    kw_list = sorted({str(k).strip() for k in (keywords or []) if str(k).strip()}, key=len, reverse=True)
    candidates = sorted(set(ev_list) | set(kw_list), key=len, reverse=True)
    if not text or not candidates:
        return esc(text)
    ev_set = {e.casefold() for e in ev_list}
    pattern = re.compile("|".join(re.escape(c) for c in candidates), re.IGNORECASE)
    out: list[str] = []
    last = 0
    for match in pattern.finditer(text):
        start, end = match.span()
        if start > last:
            out.append(esc(text[last:start]))
        matched = match.group(0)
        cls = "rl-mark" if matched.casefold() in ev_set else "rl-kw"
        out.append(f'<mark class="{cls}">{esc(matched)}</mark>')
        last = end
    out.append(esc(text[last:]))
    return "".join(out)


def highlight_evidence(content: str, evidences: list[str]) -> str:
    """把原文中的证据片段加 <mark> 高亮；全部内容先转义，按片段长度从长到短替换。"""
    return highlight_text(content, evidences, None)


# ---------------------------------------------------------------------------
# 静态样式
# ---------------------------------------------------------------------------
GLOBAL_CSS = r"""
<style>
:root{
  --rl-primary:#2563EB; --rl-primary-ink:#1D4ED8; --rl-ink:#1F2937; --rl-muted:#6B7280;
  --rl-faint:#94A3B8; --rl-line:#E8EBF0; --rl-soft:#F6F7F9; --rl-radius:8px;
}
html { scroll-behavior: smooth; }
div[data-testid="stElementContainer"]:has(iframe[title="rl-ux-bridge"]) { display: none !important; }
.stMainBlockContainer { padding-top: 0.9rem; padding-bottom: 3rem; max-width: 1500px; }
[data-testid="stHeader"] { background: transparent !important; pointer-events: none; }
[data-testid="stHeader"] > * { pointer-events: auto; }
.stMain h1 { font-size: 1.85rem !important; line-height: 1.25 !important; padding-bottom: 0.25rem !important; }
.stMain [data-testid="stElementContainer"]:has(h1) { min-height: 62px; flex: 0 0 auto; }
.stMain [data-testid="stElementContainer"]:has(h5) { min-height: 22px; }
.stMain [data-testid="stCaptionContainer"] { font-size: 12px; color: var(--rl-muted); }
.stMain [data-testid="stAlert"] { padding: 0.55rem 0.85rem; border-radius: 8px; }
.stMain [data-testid="stAlert"] p { font-size: 13px; line-height: 1.55; }
.stMain [data-testid="stMarkdownContainer"] h5 { font-size: 16px !important; font-weight: 700 !important; color: var(--rl-ink); padding: 0; margin: 0; }
.stMain hr { margin: 0.6rem 0; border-color: #EEF1F5; }
.stSidebar [data-testid="stSidebarContent"] { padding-top: 1.1rem; }
[data-testid="stSidebar"] button[aria-label="Collapse sidebar"] { visibility: visible !important; opacity: .72; }
[data-testid="stSidebar"] button[aria-label="Collapse sidebar"]:hover { opacity: 1; }

/* ---------- 页面切换过渡 ---------- */
@keyframes rlFade { from { opacity: 0; transform: translateY(5px); } to { opacity: 1; transform: none; } }
.st-key-page_dash, .st-key-page_data, .st-key-page_quality, .st-key-page_actions { animation: rlFade .22s ease-out; }

/* ---------- 导航（radio 改造成分段 Tab） ---------- */
.st-key-nav { margin: 0; }
.st-key-nav [data-testid="stRadioGroup"] {
  gap: 2px; background: #F1F5F9; padding: 4px; border-radius: 10px; width: fit-content;
  flex-wrap: nowrap; border: 1px solid #E8EBF0;
}
.st-key-nav [data-testid="stRadioGroup"] > div {
  border-radius: 8px; transition: background .18s ease, box-shadow .18s ease;
}
.st-key-nav [data-testid="stRadioOption"] {
  padding: 7px 15px !important; margin: 0 !important; border-radius: 8px; cursor: pointer;
}
.st-key-nav [data-testid="stRadioOption"] > div > div:first-child { display: none !important; }
.st-key-nav [data-testid="stRadioOption"] div[data-testid="stMarkdownContainer"] p {
  font-size: 14px !important; color: #4B5563; font-weight: 500; margin: 0; line-height: 1.4;
  transition: color .18s ease;
}
.st-key-nav [data-testid="stRadioGroup"] > div[data-selected="true"] {
  background: #FFFFFF;
  box-shadow: 0 1px 2px rgba(15,23,42,.10), inset 0 -2px 0 var(--rl-primary);
}
.st-key-nav [data-testid="stRadioGroup"] > div[data-selected="true"] p { color: var(--rl-primary-ink) !important; font-weight: 700 !important; }

/* ---------- 通用卡片（带 key 的容器） ---------- */
.st-key-sec_sentiment, .st-key-sec_themes, .st-key-sec_trend, .st-key-sec_pains,
.st-key-sec_summary, .st-key-sec_drilldown, .st-key-sec_priority, .st-key-dash_filter_card,
.st-key-context_qoq, .st-key-context_alert, .st-key-sec_compare, .st-key-dash_empty {
  background: #FFFFFF; border: 1px solid var(--rl-line); border-radius: var(--rl-radius);
  padding: 16px !important; box-shadow: 0 1px 2px rgba(15,23,42,.04);
  gap: 0.55rem; scroll-margin-top: 78px;
}
/* L1 洞察摘要自身已是卡片，外层容器只负责定位，不重复加边框 */
.st-key-sec_insight { gap: 0 !important; margin: 0 0 2px; }
.st-key-sec_sentiment, .st-key-sec_themes, .st-key-sec_trend, .st-key-sec_pains { min-height: 420px; }
.st-key-dash_filter_card { padding: 12px 16px !important; }
@keyframes rlFlash {
  0% { box-shadow: 0 0 0 3px rgba(37,99,235,.45); background: #EFF6FF; }
  100% { box-shadow: 0 1px 2px rgba(15,23,42,.04); background: #FFFFFF; }
}
.rl-flash { animation: rlFlash 1.6s ease-out; }

/* ---------- KPI 交互卡片 ---------- */
.rl-kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 2px 0 10px; }
.rl-kpi {
  position: relative; display: flex; flex-direction: column; align-items: flex-start; gap: 4px;
  text-align: left; background: #FFFFFF; border: 1px solid var(--rl-line); border-radius: var(--rl-radius);
  padding: 14px 16px; box-shadow: 0 1px 2px rgba(15,23,42,.04); cursor: pointer; min-height: 106px;
  font-family: inherit; color: inherit; width: 100%;
  transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease;
  -webkit-appearance: none; appearance: none;
}
.rl-kpi:hover { transform: translateY(-2px) scale(1.01); box-shadow: 0 8px 20px rgba(37,99,235,.13); border-color: #BFD3F5; }
.rl-kpi:focus-visible { outline: 2px solid var(--rl-primary); outline-offset: 2px; }
.rl-kpi-label { font-size: 12px; color: var(--rl-muted); font-weight: 600; letter-spacing: .2px; }
.rl-kpi-value { font-size: 24px; line-height: 1.25; font-weight: 800; color: var(--rl-primary-ink); display: flex; align-items: baseline; gap: 4px; }
.rl-kpi-value small { font-size: 13px; font-weight: 600; color: #475569; }
.rl-kpi-value.rl-topic { font-size: 21px; }
.rl-kpi-sub { font-size: 12px; color: var(--rl-muted); line-height: 1.45; }
.rl-kpi-delta { display: inline-block; margin-left: 2px; font-size: 11.5px; font-weight: 700; padding: 1px 6px; border-radius: 999px; vertical-align: middle; }
.rl-kpi-delta.up { color: #15803D; background: #DCFCE7; }
.rl-kpi-delta.down { color: #B91C1C; background: #FEE2E2; }
.rl-kpi-cta { position: absolute; right: 12px; top: 11px; font-size: 11px; color: var(--rl-faint); opacity: 0; transform: translateY(2px); transition: all .18s ease; }
.rl-kpi:hover .rl-kpi-cta { opacity: 1; transform: translateY(0); color: var(--rl-primary); }

/* ---------- 效率对比条 ---------- */
.rl-eff-strip {
  display: flex; flex-wrap: wrap; align-items: center; gap: 4px 18px; background: #F8FAFC;
  border: 1px solid var(--rl-line); border-left: 3px solid var(--rl-primary); border-radius: var(--rl-radius);
  padding: 8px 14px; font-size: 12px; color: #475569; margin-bottom: 12px; line-height: 1.6;
}
.rl-eff-strip b { color: var(--rl-ink); font-weight: 700; }
.rl-eff-strip .rl-eff-note { color: var(--rl-faint); }

/* ---------- 筛选条 / 标签 ---------- */
.rl-filter-count { font-size: 12px; color: #475569; background: #F1F5F9; padding: 2px 9px; border-radius: 999px; white-space: nowrap; }
.rl-filter-count b { color: var(--rl-primary-ink); }
.rl-filter-hint { font-size: 12px; color: var(--rl-faint); }
.st-key-chip_remove_senti button, .st-key-chip_remove_topic button, .st-key-chip_remove_date button,
.st-key-chip_remove_keyword button, .st-key-chip_clear_all button, .st-key-empty_clear_all button {
  font-size: 12px !important; padding: 2px 10px !important; min-height: 28px !important; height: 28px !important;
  border-radius: 999px !important;
}
.st-key-chip_remove_senti button, .st-key-chip_remove_topic button, .st-key-chip_remove_date button,
.st-key-chip_remove_keyword button {
  background: #EFF6FF !important; border-color: #BFDBFE !important; color: #1D4ED8 !important;
}
.st-key-chip_remove_senti button:hover, .st-key-chip_remove_topic button:hover, .st-key-chip_remove_date button:hover,
.st-key-chip_remove_keyword button:hover { background: #DBEAFE !important; border-color: #93C5FD !important; }
.st-key-chip_remove_senti button p, .st-key-chip_remove_topic button p, .st-key-chip_remove_date button p,
.st-key-chip_remove_keyword button p, .st-key-chip_clear_all button p, .st-key-empty_clear_all button p { font-size: 12px !important; }
.st-key-chip_remove_senti button p, .st-key-chip_remove_topic button p, .st-key-chip_remove_date button p,
.st-key-chip_remove_keyword button p { color: #1D4ED8 !important; font-weight: 600 !important; }
.st-key-dl_filtered_csv button, .st-key-dl_filtered_xlsx button {
  padding: 4px 11px !important; min-height: 34px !important; height: 34px !important; font-size: 12.5px !important;
}
.st-key-dl_filtered_csv button p, .st-key-dl_filtered_xlsx button p { font-size: 12.5px !important; }
.st-key-pie_leg_positive button, .st-key-pie_leg_neutral button, .st-key-pie_leg_negative button,
.st-key-pie_leg_good button, .st-key-pie_leg_bad button {
  font-size: 12px !important; padding: 4px 12px !important; min-height: 32px !important; height: 32px !important;
  border-radius: 999px !important; border: 1px solid #E2E8F0 !important;
}
.st-key-pie_leg_positive button p, .st-key-pie_leg_neutral button p, .st-key-pie_leg_negative button p,
.st-key-pie_leg_good button p, .st-key-pie_leg_bad button p { font-size: 12px !important; }
.st-key-pie_leg_positive button::before, .st-key-pie_leg_good button::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: #2E7D32; display: inline-block; margin-right: 6px; flex: none; }
.st-key-pie_leg_neutral button::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: #8A8F98; display: inline-block; margin-right: 6px; flex: none; }
.st-key-pie_leg_negative button::before, .st-key-pie_leg_bad button::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: #C62828; display: inline-block; margin-right: 6px; flex: none; }

.st-key-dismiss_mode_banner button {
  min-height: 34px !important; height: 34px !important; width: 34px !important; padding: 0 !important;
  border-radius: 50% !important; border: 1px solid #E2E8F0 !important; background: #FFFFFF !important;
  color: #64748B !important; font-size: 16px !important; line-height: 1 !important;
}
.st-key-dismiss_mode_banner button:hover { background: #F1F5F9 !important; color: #1F2937 !important; }
.st-key-dismiss_mode_banner button p { font-size: 16px !important; line-height: 1 !important; }

/* ---------- 示例数据状态条（v1.3.3）---------- */
/* st.container(border=True) 承载：容器底色与边框走 info 蓝，内容里的徽章 / 标题 / 次级说明分层 */
.st-key-demo_state {
  background: #EFF6FF !important; border: 1px solid #BFDBFE !important;
  border-left: 3px solid #2563EB !important; border-radius: 10px !important;
  padding: 9px 14px !important;
}
.st-key-demo_state [data-testid="stMarkdownContainer"] { margin: 0 !important; }
.rl-demo-notice { display: block; }
.rl-demo-top { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.rl-demo-badge {
  display: inline-block; background: #2563EB; color: #FFFFFF; font-size: 12px; font-weight: 600;
  padding: 2px 9px; border-radius: 999px; line-height: 1.7; flex: none;
}
.rl-demo-title { font-size: 14px; font-weight: 600; color: #1E3A8A !important; }
.rl-demo-count { font-size: 12px; color: #64748B !important; margin-left: auto; }
.rl-demo-sub { font-size: 12.5px; color: #475569 !important; line-height: 1.6; margin-top: 5px !important; }
.st-key-demo_banner_import button {
  min-height: 34px !important; height: 34px !important; font-size: 12.5px !important;
  padding: 4px 12px !important; border-radius: 8px !important; white-space: nowrap !important;
}

/* ---------- 空状态 ---------- */
.rl-empty {
  display: flex; align-items: center; gap: 8px; padding: 10px 12px; background: #FAFBFC;
  border: 1px dashed #E2E8F0; border-radius: var(--rl-radius); color: #94A3B8; font-size: 12px; line-height: 1.5;
}
.rl-empty svg { width: 16px; height: 16px; flex: none; stroke: #CBD5E1; }
.rl-empty b { color: #64748B; font-weight: 600; }

/* ---------- 高频观点摘要表（纯前端排序 / 拖拽列宽 / 行内展开） ---------- */
.rl-table-wrap { overflow-x: auto; border: 1px solid var(--rl-line); border-radius: var(--rl-radius); background: #FFFFFF; }
table.rl-table { border-collapse: collapse; width: 100%; table-layout: fixed; font-size: 13px; color: var(--rl-ink); min-width: 780px; }
.rl-table thead th {
  position: relative; background: #EEF2F7; color: #334155; font-weight: 700; font-size: 12px;
  text-align: left; padding: 9px 10px; border-bottom: 1px solid #DDE4ED; white-space: nowrap; vertical-align: middle;
}
.rl-table th.rl-num, .rl-table td.rl-num { text-align: right; }
.rl-table tbody td { padding: 9px 10px; border-bottom: 1px solid #F1F5F9; vertical-align: top; line-height: 1.55; word-break: break-word; }
.rl-table tbody tr.rl-row-main { cursor: pointer; transition: background .12s ease; }
.rl-table tbody tr.rl-row-main:hover { background: #F1F5FA; }
.rl-table tbody tr.rl-row-main.is-active { background: #EFF6FF; }
.rl-table tbody tr.rl-row-main.is-active td:first-child { box-shadow: inset 3px 0 0 var(--rl-primary); }
/* L4 摘要表：按主导情感做极浅行底色，hover 统一整行高亮 */
.rl-table tbody tr.rl-row-main.row-pos { background: #F7FCF8; }
.rl-table tbody tr.rl-row-main.row-neg { background: #FFF8F8; }
.rl-table tbody tr.rl-row-main.row-neu { background: #FFFFFF; }
.rl-table tbody tr.rl-row-main:hover { background: #EEF4FF; }
.rl-table tbody tr.rl-row-main.is-active:hover { background: #EFF6FF; }
.rl-topic-cell { font-weight: 700; color: #111827; }
.rl-chevron { display: inline-block; width: 12px; margin-right: 3px; color: #94A3B8; transition: transform .18s ease; }
tr.rl-row-main[aria-expanded="true"] .rl-chevron { transform: rotate(90deg); color: var(--rl-primary); }
.rl-sort { all: unset; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; color: inherit; font: inherit; }
.rl-sort:hover { color: var(--rl-primary); }
.rl-sort:focus-visible { outline: 2px solid var(--rl-primary); outline-offset: 2px; border-radius: 3px; }
.rl-sort .rl-arrow { font-size: 11px; color: #94A3B8; }
.rl-resizer { position: absolute; top: 0; right: -3px; width: 7px; height: 100%; cursor: col-resize; z-index: 2; touch-action: none; }
.rl-resizer::after { content: ""; position: absolute; left: 3px; top: 25%; height: 50%; width: 1px; background: #94A3B8; opacity: 0; transition: opacity .15s ease; }
.rl-table thead th:hover .rl-resizer::after { opacity: .8; }
.rl-badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 600; white-space: nowrap; }
.rl-badge.pos { background: #E8F5E9; color: #2E7D32; }
.rl-badge.neu { background: #F1F5F9; color: #64748B; }
.rl-badge.neg { background: #FDECEC; color: #C62828; }
tr.rl-detail-row td { background: #FBFCFE; padding: 0 12px 12px 26px !important; border-bottom: 1px solid var(--rl-line); }
tr.rl-detail-row[hidden] { display: none; }
.rl-detail-title { font-size: 12px; color: #64748B; padding-top: 10px; }
.rl-snippet { background: #FFFFFF; border: 1px solid var(--rl-line); border-radius: var(--rl-radius); padding: 10px 12px; margin-top: 8px; }
.rl-snippet-meta { font-size: 12px; color: #64748B; margin-bottom: 4px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.rl-snippet-text { font-size: 13px; line-height: 1.65; color: #374151; white-space: pre-wrap; }
.rl-snippet-foot { margin-top: 8px; display: flex; justify-content: flex-end; }

/* ---------- 复制按钮 / 高亮 ---------- */
.rl-copy {
  border: 1px solid #BFDBFE; background: #EFF6FF; color: var(--rl-primary-ink); border-radius: 999px;
  padding: 3px 11px; font-size: 12px; font-weight: 600; cursor: pointer; line-height: 1.5;
  transition: background .15s ease, color .15s ease, border-color .15s ease; font-family: inherit; white-space: nowrap;
}
.rl-copy:hover { background: #DBEAFE; border-color: #93C5FD; }
.rl-copy.is-copied { background: #DCFCE7; border-color: #86EFAC; color: #15803D; }
.rl-mark { background: #FEF3C7; color: #92400E; padding: 0 3px; border-radius: 3px; font-weight: 600; }
.rl-kw { background: #DBEAFE; color: #1D4ED8; padding: 0 3px; border-radius: 3px; font-weight: 700; }
.rl-badge.cal { background: #EDE9FE; color: #6D28D9; }
.rl-manual { color: #6D28D9; font-weight: 600; }
.rl-sub { font-size: 12px; font-weight: 400; color: #94A3B8; margin-left: 6px; }
.rl-calib-quote {
  background: #F8FAFC; border: 1px solid #E2E8F0; border-left: 3px solid var(--rl-primary);
  border-radius: 6px; padding: 10px 12px; font-size: 13.5px; line-height: 1.7; color: #1F2937;
  white-space: pre-wrap; margin-top: 4px;
}

/* ---------- 周期对比卡片 ---------- */
.rl-cmp { display: flex; flex-direction: column; gap: 8px; }
.rl-cmp-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.rl-cmp-pill { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }
.rl-cmp-pill.good { background: #DCFCE7; color: #15803D; }
.rl-cmp-pill.bad { background: #FEE2E2; color: #B91C1C; }
.rl-cmp-pill.flat { background: #F1F5F9; color: #475569; }
.rl-cmp-range { font-size: 12px; color: #64748B; }
.rl-cmp-range i { font-style: normal; color: #94A3B8; margin: 0 8px; }
.rl-cmp-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.rl-cmp-metric { display: flex; flex-direction: column; gap: 2px; background: #F8FAFC; border: 1px solid #EEF2F7; border-radius: 6px; padding: 8px 10px; }
.rl-cmp-label { font-size: 11.5px; color: #64748B; font-weight: 600; }
.rl-cmp-value { font-size: 13px; color: #1F2937; font-weight: 700; }
.rl-cmp-value i { font-style: normal; color: #94A3B8; font-weight: 400; margin: 0 2px; }
.rl-cmp-delta { font-size: 11.5px; font-weight: 700; }
.rl-cmp-delta.good { color: #15803D; }
.rl-cmp-delta.bad { color: #B91C1C; }
.rl-cmp-delta.flat { color: #64748B; }
.rl-cmp-topics { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 12px; color: #475569; line-height: 1.6; }
.rl-cmp-topics b { font-weight: 600; margin-right: 4px; }
.rl-cmp-worse b { color: #B91C1C; }
.rl-cmp-better b { color: #15803D; }

/* ---------- 原文详情卡片 ---------- */
.rl-review-card { border: 1px solid var(--rl-line); border-radius: var(--rl-radius); padding: 12px 14px; margin-bottom: 10px; background: #FFFFFF; transition: box-shadow .15s ease, border-color .15s ease; }
.rl-review-card:hover { border-color: #CBD5E1; box-shadow: 0 3px 10px rgba(15,23,42,.06); }
.rl-review-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: #64748B; margin-bottom: 6px; }
.rl-review-id { font-weight: 700; color: var(--rl-ink); font-size: 13px; }
.rl-review-head .rl-copy { margin-left: auto; }
.rl-review-text { font-size: 13.5px; line-height: 1.75; color: var(--rl-ink); white-space: pre-wrap; }
.rl-review-summary { margin-top: 8px; font-size: 12px; color: #64748B; background: #F8FAFC; border-radius: 6px; padding: 6px 9px; }
.rl-review-evidence { margin-top: 8px; padding-top: 8px; border-top: 1px dashed #E5E7EB; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.rl-ev-chip { font-size: 11.5px; background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 999px; padding: 2px 8px; color: #475569; line-height: 1.5; }
.rl-ev-label { font-size: 11.5px; color: var(--rl-faint); }

/* ---------- 页签与表单控件微调 ---------- */
.st-key-drill_tabs [role="tablist"] { gap: 4px; background: #F1F5F9; padding: 4px; border-radius: 8px; border-bottom: none; overflow-x: auto; flex-wrap: nowrap; }
.st-key-drill_tabs [role="tab"] { border-radius: 6px; padding: 6px 10px; min-width: 0; }
.st-key-drill_tabs [role="tab"][aria-selected="true"] { background: #FFFFFF; box-shadow: 0 1px 2px rgba(15,23,42,.10); }
.st-key-drill_tabs [role="tab"] p { font-size: 13px; font-weight: 500; white-space: nowrap; }
.st-key-drill_tabs [role="tab"][aria-selected="true"] p { font-weight: 700; color: var(--rl-primary-ink); }

/* ---------- 图表结论句（数据驱动，无 LLM 也出） ---------- */
.rl-takeaway {
  display: flex; align-items: flex-start; gap: 8px; font-size: 13px; line-height: 1.6;
  color: #334155; background: #F8FAFC; border-left: 3px solid var(--rl-primary);
  border-radius: 6px; padding: 7px 10px; margin: 2px 0 4px;
}
.rl-takeaway-tag {
  flex: none; font-size: 11px; font-weight: 700; color: #1D4ED8; background: #DBEAFE;
  border-radius: 999px; padding: 1px 8px; margin-top: 1px; white-space: nowrap;
}
.rl-takeaway-text { min-width: 0; }

/* ---------- L1 智能舆情洞察摘要 ---------- */
.rl-insight {
  background: linear-gradient(135deg, #F4F8FF 0%, #F8FBFF 58%, #FFFFFF 100%);
  border: 1px solid #D7E5FF; border-left: 4px solid var(--rl-primary); border-radius: 10px;
  padding: 15px 18px 14px; box-shadow: 0 2px 10px rgba(37, 99, 235, .07);
}
.rl-insight-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 9px; }
.rl-insight-kicker { display: inline-flex; align-items: center; gap: 7px; font-size: 13px; font-weight: 800; color: #1D4ED8; letter-spacing: .3px; }
.rl-insight-kicker::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--rl-primary); box-shadow: 0 0 0 3px rgba(37, 99, 235, .14); }
.rl-insight-scope { font-size: 11.5px; color: #64748B; background: rgba(255, 255, 255, .78); border: 1px solid #DCE7FF; border-radius: 999px; padding: 2px 9px; }
.rl-insight-scope-pending { color: #1D4ED8; border-color: #BFDBFE; background: #EFF6FF; }
.rl-insight-scope-pending::before { content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 6px; border-radius: 50%; background: var(--rl-primary); animation: rl-pulse 1.1s ease-in-out infinite; }
@keyframes rl-pulse { 0%, 100% { opacity: .25; } 50% { opacity: 1; } }
.rl-insight-alert { display: flex; gap: 9px; align-items: flex-start; background: #FEF2F2; border: 1px solid #FECACA; border-radius: 8px; padding: 8px 11px; margin-bottom: 9px; }
.rl-insight-alert .rl-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #DC2626; margin-top: 5px; box-shadow: 0 0 0 3px rgba(220, 38, 38, .14); }
.rl-insight-alert b { display: block; color: #B91C1C; font-size: 12.5px; margin-bottom: 1px; }
.rl-insight-alert span { color: #7F1D1D; font-size: 12.5px; line-height: 1.55; }
.rl-insight-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.rl-insight-list li { display: flex; gap: 10px; align-items: flex-start; padding: 7px 10px; border-radius: 8px; background: rgba(255, 255, 255, .74); border: 1px solid #EAF0F8; }
.rl-insight-list li.tone-risk { border-color: #FBD5D5; background: rgba(255, 250, 250, .86); }
.rl-insight-list li.tone-good { border-color: #D5EFDD; }
.rl-insight-list li.tone-action { border-color: #D6E4FF; }
.rl-insight-tag { flex: none; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; margin-top: 1px; }
.rl-insight-list li.tone-info .rl-insight-tag { background: #EEF2F7; color: #475569; }
.rl-insight-list li.tone-risk .rl-insight-tag { background: #FEE2E2; color: #B91C1C; }
.rl-insight-list li.tone-good .rl-insight-tag { background: #DCFCE7; color: #15803D; }
.rl-insight-list li.tone-action .rl-insight-tag { background: #DBEAFE; color: #1D4ED8; }
.rl-insight-body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.rl-insight-body b { font-size: 13px; color: #1F2937; line-height: 1.45; }
.rl-insight-body p { margin: 0; font-size: 12.5px; color: #4B5563; line-height: 1.62; }
.rl-insight-list li.tone-risk b { color: #991B1B; }
.rl-insight-list li.tone-good b { color: #166534; }
.rl-insight-list li.tone-action b { color: #1E40AF; }
.rl-insight-note { font-size: 11.5px; color: #94A3B8; margin-top: 7px; }

/* ---------- L3 负面痛点业务优先级列表 ---------- */
.rl-pri-list { display: flex; flex-direction: column; gap: 8px; }
.rl-pri-item {
  display: flex; gap: 10px; padding: 10px 12px; border: 1px solid #E8EDF5; border-radius: 8px;
  background: #FFFFFF; transition: border-color .15s ease, box-shadow .15s ease;
}
.rl-pri-item:hover { border-color: #CBD5E1; box-shadow: 0 3px 10px rgba(15, 23, 42, .05); }
.rl-pri-item.is-top { background: linear-gradient(90deg, #FFF6F6, #FFFFFF); border-color: #FCA5A5; }
.rl-pri-item.is-active { box-shadow: inset 3px 0 0 var(--rl-primary); background: #F7FAFF; }
.rl-pri-rank { flex: none; width: 22px; padding-top: 2px; font-size: 12px; font-weight: 800; color: #94A3B8; }
.rl-pri-item.is-top .rl-pri-rank { color: #B91C1C; }
.rl-pri-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.rl-pri-head { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.rl-tier { font-size: 11px; font-weight: 700; padding: 1px 8px; border-radius: 999px; white-space: nowrap; }
.rl-tier.block { background: #FEE2E2; color: #B91C1C; }
.rl-tier.exp { background: #FEF3C7; color: #B45309; }
.rl-tier.sug { background: #E0EAFF; color: #1D4ED8; }
.rl-pri-topic { font-size: 13px; font-weight: 700; color: #111827; }
.rl-pri-meta { font-size: 11.5px; color: #64748B; }
.rl-pri-above { color: #B91C1C; font-weight: 700; }
.rl-pri-below { color: #15803D; font-weight: 600; }
.rl-pri-quote { font-size: 12.5px; color: #475569; line-height: 1.55; background: #F8FAFC; border-radius: 6px; padding: 5px 8px; }
.rl-pri-action { font-size: 12px; color: #64748B; line-height: 1.55; }
.rl-pri-action b { color: #334155; }

/* ---------- 右侧主题洞察抽屉（宽屏浮层；窄屏改为底部面板） ---------- */
.st-key-drawer_panel {
  position: fixed; top: 84px; right: 18px; width: 380px; max-height: calc(100vh - 112px);
  overflow-y: auto; background: #FFFFFF; border: 1px solid #DCE3EE; border-radius: 12px;
  box-shadow: 0 18px 46px rgba(15, 23, 42, .22); padding: 13px 15px !important; z-index: 99990;
  scroll-margin-top: 90px; gap: .4rem;
}
.rl-drawer-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.rl-drawer-title { font-size: 15px; font-weight: 800; color: #0F172A; margin: 0; line-height: 1.4; }
.rl-drawer-sub { font-size: 11.5px; color: #64748B; margin-top: 2px; }
.rl-drawer-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 8px 0 2px; }
.rl-drawer-stat { background: #F8FAFC; border: 1px solid #EEF2F7; border-radius: 6px; padding: 6px 8px; }
.rl-drawer-stat span { display: block; font-size: 10.5px; color: #94A3B8; }
.rl-drawer-stat b { font-size: 13px; color: #1F2937; }
.rl-drawer-senti-bar { display: flex; height: 7px; border-radius: 999px; overflow: hidden; background: #F1F5F9; margin: 6px 0 2px; }
.rl-drawer-senti-bar i { display: block; height: 100%; }
.rl-drawer-section { font-size: 12px; font-weight: 700; color: #334155; margin-top: 7px; }
.rl-drawer-quote { font-size: 12.5px; line-height: 1.6; color: #374151; background: #F8FAFC; border-left: 3px solid #CBD5E1; border-radius: 0 6px 6px 0; padding: 5px 9px; margin-top: 4px; }
.rl-drawer-quote.neg { border-left-color: #EF4444; background: #FFF8F8; }
.rl-drawer-quote.pos { border-left-color: #22C55E; background: #F7FDF9; }
.rl-drawer-quote small { display: block; color: #94A3B8; font-size: 10.5px; margin-bottom: 1px; }
.rl-drawer-action { font-size: 12px; line-height: 1.6; color: #475569; background: #EFF6FF; border-radius: 6px; padding: 7px 9px; margin-top: 6px; }
.st-key-drawer_close button { font-size: 12px !important; min-height: 28px !important; padding: 2px 10px !important; border-radius: 999px !important; }

/* ---------- 数据导入工作台（单屏：拖放卡 / 回执 / 识别摘要 / 吸底操作条） ---------- */
.st-key-page_data { max-width: 960px; margin: 0 auto; width: 100%; gap: .55rem !important; }
.st-key-page_data [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
.rl-import-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; margin: 0; }
.rl-import-head .rl-import-title { font-size: 22px; font-weight: 800; color: var(--rl-ink); line-height: 1.3; margin: 0; padding: 0; }
.rl-import-head .rl-import-sub { font-size: 12.5px !important; color: var(--rl-muted) !important; margin: 5px 0 0 !important; line-height: 1.55 !important; }
.rl-import-chip { display: inline-block; flex: none; font-size: 12px; padding: 3px 10px; border-radius: 999px; background: #F1F5F9; color: #475569; white-space: nowrap; margin-top: 3px; border: 1px solid #E8EBF0; }
.rl-import-chip.is-pending { background: #FEF3C7; color: #B45309; border-color: #FDE68A; }
.st-key-import_source_card { background: #FFFFFF; border: 1px solid var(--rl-line); border-radius: 10px; padding: 10px 14px !important; gap: .4rem !important; scroll-margin-top: 78px; }
.st-key-import_source_slot [data-testid="stFileUploader"] > label { display: none !important; }
.st-key-import_source_slot [data-testid="stElementContainer"]:has(.rl-import-flag) { display: none !important; }
.st-key-import_source_slot:has(.rl-import-flag.is-uploaded) [data-testid="stFileUploader"] { display: none !important; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] {
  display: flex !important; flex-direction: column !important; align-items: center !important; justify-content: center !important;
  gap: 6px !important; min-height: 128px; padding: 14px 16px !important; cursor: pointer;
  border: 1.5px dashed #BFD3F5 !important; border-radius: 12px !important; background: #F8FAFF !important;
  transition: border-color .15s ease, background .15s ease;
}
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"]:hover { border-color: var(--rl-primary) !important; background: #F1F6FF !important; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"]::before {
  content: "拖拽 CSV / Excel 到这里，或点击选择文件"; order: 1;
  font-size: 15px; font-weight: 700; color: #1E3A5F; line-height: 1.4; text-align: center;
}
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"]::after {
  content: "支持 .csv / .xlsx · 单文件 ≤ 10MB · 必填列「评论内容」，其余可留空"; order: 2;
  font-size: 12px; color: #64748B; line-height: 1.5; text-align: center;
}
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] > span:has(button) { order: 3; margin-top: 2px; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] [data-testid="stFileUploaderDropzoneInstructions"] { display: none !important; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] button {
  background: var(--rl-primary) !important; color: #FFFFFF !important; border: none !important;
  border-radius: 999px !important; min-height: 34px !important; height: 34px !important; padding: 4px 16px !important;
  box-shadow: 0 2px 6px rgba(37, 99, 235, .22) !important;
}
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] button:hover { background: var(--rl-primary-ink) !important; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] { display: none !important; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] button::after { content: "选择文件"; font-size: 13px; font-weight: 600; color: #FFFFFF; margin-left: 3px; }
.st-key-import_source_slot [data-testid="stFileUploaderDropzone"] button [data-testid="stIconMaterial"] { color: #FFFFFF !important; font-size: 17px !important; }
.st-key-import_receipt { background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 10px; padding: 10px 14px !important; }
.rl-receipt-main { font-size: 13px; color: #14532D; line-height: 1.5; word-break: break-all; }
.rl-receipt-main b { font-weight: 800; }
.rl-receipt-meta { color: #166534; font-size: 12px; }
.rl-receipt-sub { font-size: 12px; color: #15803D; margin-top: 2px; line-height: 1.45; }
.st-key-import_receipt button { min-height: 30px !important; padding: 3px 12px !important; border-radius: 999px !important; background: #FFFFFF !important; border: 1px solid #BBF7D0 !important; color: #166534 !important; width: auto !important; }
.st-key-import_receipt button p { font-size: 12px !important; color: #166534 !important; font-weight: 600; }
.st-key-import_secondary { margin-top: 0; }
.st-key-import_secondary button { background: transparent !important; border: none !important; min-height: 26px !important; padding: 1px 8px !important; color: var(--rl-primary-ink) !important; }
.st-key-import_secondary button:hover { background: #EFF6FF !important; }
.st-key-import_secondary button p { font-size: 12.5px !important; color: var(--rl-primary-ink) !important; font-weight: 500; }
.st-key-import_check_card { background: #FFFFFF; border: 1px solid var(--rl-line); border-radius: 10px; padding: 8px 14px !important; gap: 0 !important; scroll-margin-top: 78px; }
.rl-check-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.rl-check-title { font-size: 13px; font-weight: 700; color: #111827; line-height: 1.4; }
.rl-imp-badge { font-size: 11px; font-weight: 700; padding: 1px 8px; border-radius: 999px; white-space: nowrap; line-height: 1.7; }
.rl-imp-badge.ok { background: #DCFCE7; color: #15803D; }
.rl-imp-badge.edit { background: #DBEAFE; color: #1D4ED8; }
.rl-imp-badge.err { background: #FEE2E2; color: #B91C1C; }
.rl-imp-badge.warn { background: #FEF3C7; color: #B45309; }
.rl-imp-badge.plain { background: #F1F5F9; color: #64748B; }
.rl-check-line { font-size: 12.5px; color: #475569; margin-top: 3px; line-height: 1.45; }
.rl-check-line .rl-map-item { display: inline-block; margin-right: 12px; white-space: nowrap; }
.rl-check-line .rl-map-item em { font-style: normal; color: #334155; font-weight: 600; }
.rl-check-line .rl-map-item.is-missing { color: #94A3B8; }
.rl-check-line .rl-map-item.is-missing em { color: #64748B; }
.rl-check-sep { border-top: 1px dashed var(--rl-line); margin: 4px 0 3px; height: 0; }
.rl-check-note { font-size: 12px; color: #B91C1C; margin-top: 4px; line-height: 1.5; }
.st-key-import_check_card [data-testid="stExpander"] { border: none !important; background: transparent !important; box-shadow: none !important; margin: 0 !important; }
.st-key-import_check_card [data-testid="stExpander"] details { border: none !important; background: transparent !important; }
.st-key-import_check_card [data-testid="stExpander"] summary { padding: 2px 0 1px !important; min-height: 24px !important; height: 24px !important; background: transparent !important; }
.st-key-import_check_card [data-testid="stExpander"] summary:hover { color: var(--rl-primary-ink) !important; }
.st-key-import_check_card [data-testid="stExpander"] summary p { font-size: 12.5px !important; font-weight: 500 !important; color: var(--rl-primary-ink) !important; }
.st-key-import_check_card [data-testid="stExpander"] summary span[data-testid="stIconMaterial"] { font-size: 18px !important; color: #64748B !important; }
/* 操作条默认在文档流内紧随内容（贴近「核对 → 开始分析」的动线，不被云端 Manage app 浮钮遮挡）；
   仅当主区内容超出一屏（展开明细 / 矮窗口）时由脚本加 .is-fixed 吸底，并自动避让右下角浮钮 */
.st-key-import_dock {
  background: #FFFFFF; border: 1px solid #D7E5FF; border-left: 3px solid var(--rl-primary); border-radius: 12px;
  box-shadow: 0 6px 18px rgba(15, 23, 42, .10); padding: 9px 14px !important; gap: .3rem;
}
.st-key-import_dock.is-fixed {
  position: fixed; left: 18px; right: auto; bottom: 10px; z-index: 70;
  box-shadow: 0 10px 28px rgba(15, 23, 42, .14);
}
.rl-dock-label { font-size: 11px; color: #94A3B8; line-height: 1.3; }
.rl-dock-val { font-size: 13.5px; font-weight: 700; color: #111827; line-height: 1.45; }
.rl-dock-hint { font-size: 11.5px; color: #B45309; margin-top: 2px; line-height: 1.4; }
.st-key-import_dock [data-testid="stHorizontalBlock"] { align-items: center; }
.st-key-import_dock_actions { justify-content: flex-end; width: 100%; }
.st-key-import_dock button { min-height: 38px !important; border-radius: 8px !important; padding: 5px 14px !important; }
.st-key-import_dock button p { font-size: 13px !important; font-weight: 600; }
.st-key-import_dock [data-testid="stBaseButton-primary"] { padding: 5px 18px !important; }
.st-key-import_dock [data-testid="stBaseButton-primary"] p { font-weight: 700 !important; }
.st-key-import_dock [data-testid="stMarkdownContainer"] p { margin-bottom: 0; }

/* ---------- 响应式：1280 以下图表纵向堆叠 ---------- */
@media (max-width: 1366px) {
  /* 五列指标在窄屏（1280/1366）下避免数值被省略号截断 */
  [data-testid="stMetricValue"],
  [data-testid="stMetricValue"] * { font-size: 1.35rem !important; line-height: 1.4 !important; }
}
@media (max-width: 1280px) {
  .st-key-chart_row_top [data-testid="stHorizontalBlock"],
  .st-key-chart_row_bottom [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
  .st-key-chart_row_top [data-testid="stHorizontalBlock"] > div,
  .st-key-chart_row_bottom [data-testid="stHorizontalBlock"] > div { min-width: 100% !important; flex: 1 1 100% !important; }
  .rl-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 900px) {
  .rl-kpi-grid { grid-template-columns: 1fr; }
  .rl-cmp-metrics { grid-template-columns: 1fr; }
  .rl-cmp-topics { flex-direction: column; gap: 2px; }
  .st-key-drawer_panel { top: auto; right: 0; left: 0; bottom: 0; width: 100%; max-height: 58vh; border-radius: 12px 12px 0 0; }
  .rl-import-head { flex-direction: column; gap: 6px; }
  .rl-import-chip { margin-top: 0; }
}
.stMain button:focus-visible, .stSidebar button:focus-visible { outline: 2px solid var(--rl-primary); outline-offset: 2px; }
</style>
"""

PARENT_SCRIPT = r"""
(function(){
  var w = window.parent, d;
  try { d = w.document; } catch (e) { return; }
  // 0) 导入页操作条排布 / 切页回顶：每次注入都重新注册（Streamlit 重跑会重建桥接 iframe，旧 iframe 域的定时器与观察器会被销毁），
  //    各部分独立兜底，避免一处失败导致全部失效；重复注册时函数幂等，无副作用
  //    操作条按需吸底：默认随内容高度排布，溢出时吸底并避让右下角浮钮
  w.__rlPlaceDock = function(){
    var el = d.querySelector('.st-key-import_dock');
    if (!el) return;
    var page = d.querySelector('.st-key-page_data');
    var main = d.querySelector('[data-testid="stMain"]');
    // 估算「操作条回到文档流」时的总高度：吸底态 scrollHeight 含我们补的 padding-bottom 且不含操作条本身，需还原后再比较，
    // 否则收起明细后 padding 会把页面撑高、操作条永远吸底
    var fixedNow = el.classList.contains('is-fixed');
    var pad = 0;
    if (page) { pad = parseFloat(w.getComputedStyle(page).paddingBottom) || 0; }
    var dockH = el.offsetHeight || 58;
    var need = false;
    if (main) {
      var natural = main.scrollHeight - (fixedNow ? pad : 0) + (fixedNow ? dockH + 10 : 0);
      need = natural > main.clientHeight + 8;
    }
    el.classList.toggle('is-fixed', need);
    if (!need) {
      el.style.position = ''; el.style.left = ''; el.style.width = ''; el.style.right = ''; el.style.bottom = '';
      if (page) page.style.removeProperty('padding-bottom');
      return;
    }
    // 避让右下角浮钮（Streamlit Cloud 的 Manage app 等）：在应用文档与顶层文档中查找并抬升操作条
    var lift = 10;
    try {
      var docs = [d];
      var topDoc = null;
      try { topDoc = w.top && w.top.document; } catch (e) {}
      if (topDoc && topDoc !== d) docs.push(topDoc);
      for (var k = 0; k < docs.length; k++) {
        var nodes = docs[k].querySelectorAll('button, a, [role="button"], [class*="manage" i], [id*="manage" i]');
        for (var i = 0; i < nodes.length; i++) {
          var n = nodes[i];
          var t = (n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim();
          if (t.length > 60 || !/manage\s*app/i.test(t)) continue;
          var mr = n.getBoundingClientRect();
          if (mr.width > 0 && mr.height > 0 && mr.right > w.innerWidth - 360 && mr.bottom > w.innerHeight - 110) {
            lift = Math.max(lift, Math.round(w.innerHeight - mr.top + 10));
          }
        }
      }
    } catch (e) {}
    el.style.position = 'fixed';
    el.style.bottom = lift + 'px';
    if (page) {
      var r = page.getBoundingClientRect();
      if (r.width > 100) {
        el.style.left = Math.max(0, Math.round(r.left)) + 'px';
        el.style.width = Math.round(r.width) + 'px';
        el.style.right = 'auto';
      }
      page.style.setProperty('padding-bottom', Math.round(el.offsetHeight + lift + 16) + 'px', 'important');
    }
  };
  w.__rlAfterRender = function(cmd){
    if (cmd !== 'scrollTop') return;
    var go = function(){
      var m = d.querySelector('[data-testid="stMain"]');
      if (m) m.scrollTop = 0;
      try { w.scrollTo(0, 0); } catch (e) {}
    };
    setTimeout(go, 40); setTimeout(go, 200); setTimeout(go, 480);
  };
  try {
    var curPage = function(){
      var keys = ['page_dash', 'page_data', 'page_quality', 'page_actions'];
      for (var i = 0; i < keys.length; i++) {
        if (d.querySelector('.st-key-' + keys[i])) return keys[i];
      }
      return null;
    };
    var lastPage = curPage();
    var obs = new w.MutationObserver(function(){
      var p = curPage();
      if (p && lastPage && p !== lastPage) w.__rlAfterRender('scrollTop');
      if (p) lastPage = p;
      w.__rlPlaceDock();
    });
    obs.observe(d.body, { childList: true, subtree: true });
  } catch (e) {}
  try { w.addEventListener('resize', function(){ w.__rlPlaceDock(); }); } catch (e) {}
  try { w.setInterval(function(){ w.__rlPlaceDock(); }, 600); } catch (e) {}
  try { w.__rlPlaceDock(); } catch (e) {}

  if (!d || w.__rlUxBound) return;
  w.__rlUxBound = true;

  function copyText(text, done) {
    var fallback = function(){
      try {
        var ta = d.createElement('textarea');
        ta.value = text; ta.setAttribute('readonly', '');
        ta.style.position = 'fixed'; ta.style.left = '-9999px'; ta.style.opacity = '0';
        d.body.appendChild(ta); ta.select();
        var ok = d.execCommand('copy');
        d.body.removeChild(ta); done(ok);
      } catch (e) { done(false); }
    };
    if (w.navigator.clipboard && w.isSecureContext) {
      w.navigator.clipboard.writeText(text).then(function(){ done(true); }).catch(fallback);
    } else { fallback(); }
  }

  // 1) 复制原文（事件委托，重跑后仍生效）
  d.addEventListener('click', function(ev){
    var t = ev.target; if (!t || !t.closest) return;
    var btn = t.closest('[data-copy]');
    if (!btn) return;
    ev.preventDefault(); ev.stopPropagation();
    var text = btn.getAttribute('data-copy') || '';
    var old = btn.getAttribute('data-label') || btn.textContent;
    btn.setAttribute('data-label', old);
    copyText(text, function(ok){
      btn.textContent = ok ? '已复制' : '复制失败';
      btn.classList.toggle('is-copied', ok);
      setTimeout(function(){ btn.textContent = old; btn.classList.remove('is-copied'); }, 1600);
    });
  });

  // 2) 指标卡点击：平滑滚动 + 高亮对应模块
  d.addEventListener('click', function(ev){
    var t = ev.target; if (!t || !t.closest) return;
    var trigger = t.closest('[data-scroll]');
    if (!trigger) return;
    ev.preventDefault();
    var target = d.querySelector('.st-key-' + trigger.getAttribute('data-scroll'));
    if (!target) return;
    target.scrollIntoView({behavior: 'smooth', block: 'start'});
    target.classList.remove('rl-flash');
    void target.offsetWidth;
    target.classList.add('rl-flash');
    setTimeout(function(){ target.classList.remove('rl-flash'); }, 1900);
  });

  // 3) 摘要表：表头排序 + 行内展开
  d.addEventListener('click', function(ev){
    var t = ev.target; if (!t || !t.closest) return;
    var sortBtn = t.closest('.rl-sort');
    if (sortBtn) {
      var table = sortBtn.closest('table.rl-table'); if (!table) return;
      var key = sortBtn.getAttribute('data-sort');
      var dir = sortBtn.getAttribute('data-dir') === 'desc' ? 'asc' : 'desc';
      table.querySelectorAll('.rl-sort').forEach(function(b){
        b.removeAttribute('data-dir'); b.setAttribute('aria-sort', 'none');
        var a = b.querySelector('.rl-arrow'); if (a) a.textContent = '↕';
      });
      sortBtn.setAttribute('data-dir', dir);
      sortBtn.setAttribute('aria-sort', dir === 'asc' ? 'ascending' : 'descending');
      var arrow = sortBtn.querySelector('.rl-arrow'); if (arrow) arrow.textContent = dir === 'asc' ? '↑' : '↓';
      var tbody = table.querySelector('tbody');
      var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr.rl-row-main'));
      rows.sort(function(a, b){
        return (Number(a.dataset[key]) - Number(b.dataset[key])) * (dir === 'asc' ? 1 : -1);
      });
      rows.forEach(function(r){
        var det = tbody.querySelector('tr.rl-detail-row[data-detail-for="' + r.dataset.rowId + '"]');
        tbody.appendChild(r); if (det) tbody.appendChild(det);
      });
      return;
    }
    if (t.closest('button, a, .rl-resizer')) return;
    var row = t.closest('tr.rl-row-main');
    if (row) {
      var tbl = row.closest('table.rl-table');
      var det = tbl && tbl.querySelector('tr.rl-detail-row[data-detail-for="' + row.dataset.rowId + '"]');
      if (!det) return;
      var willOpen = det.hasAttribute('hidden');
      if (willOpen) det.removeAttribute('hidden'); else det.setAttribute('hidden', '');
      row.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
    }
  });

  // 4) 摘要表：拖拽表头右缘调整列宽
  d.addEventListener('pointerdown', function(ev){
    var t = ev.target; if (!t || !t.closest) return;
    var handle = t.closest('.rl-resizer'); if (!handle) return;
    var th = handle.closest('th'), table = handle.closest('table.rl-table');
    if (!table || !th) return;
    ev.preventDefault(); ev.stopPropagation();
    var cols = Array.prototype.slice.call(table.querySelectorAll('colgroup col'));
    var ths = Array.prototype.slice.call(table.querySelectorAll('thead th'));
    if (!cols.length || ths.indexOf(th) < 0) return;
    if (!table.dataset.px) {
      var total = 0;
      ths.forEach(function(el, i){ var wpx = el.getBoundingClientRect().width; cols[i].style.width = Math.round(wpx) + 'px'; total += wpx; });
      table.style.width = Math.round(total) + 'px'; table.dataset.px = '1';
    }
    var idx = ths.indexOf(th);
    var startX = ev.clientX;
    var startW = parseFloat(cols[idx].style.width) || th.getBoundingClientRect().width;
    var move = function(e2){
      var wpx = Math.max(48, startW + (e2.clientX - startX));
      cols[idx].style.width = wpx + 'px';
    };
    var up = function(){
      w.removeEventListener('pointermove', move);
      w.removeEventListener('pointerup', up);
      w.removeEventListener('pointercancel', up);
    };
    w.addEventListener('pointermove', move);
    w.addEventListener('pointerup', up);
    w.addEventListener('pointercancel', up);
  });

  // 5) 1280px 以下首次进入自动收起侧栏（每个会话只做一次，之后尊重用户手动展开）
  try {
    if (w.innerWidth < 1280 && !w.sessionStorage.getItem('rl_auto_collapsed')) {
      var tries = 0;
      var timer = w.setInterval(function(){
        var btn = d.querySelector('button[aria-label="Collapse sidebar"]');
        if (btn) { w.sessionStorage.setItem('rl_auto_collapsed', '1'); btn.click(); w.clearInterval(timer); }
        else if (++tries > 25) { w.clearInterval(timer); }
      }, 200);
    }
  } catch (e) {}

})();
"""


def inject_styles() -> None:
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


def bind_parent_behaviors(*, scroll_top: bool = False) -> None:
    """注入父页面交互脚本（复制、滚动高亮、摘要表排序 / 展开 / 调列宽、窄屏收侧栏、切页回顶）。

    用零高度的同源 iframe 执行父页面事件委托；脚本自身做幂等保护，Streamlit 重跑不会重复绑定。
    `scroll_top=True` 时本轮额外执行一次「回到顶部」命令（分析完成后跳回看板用）。
    """
    prelude = (
        "<script>try{window.parent.__rlAfterRender&&window.parent.__rlAfterRender('scrollTop')}catch(e){}</script>"
        if scroll_top
        else ""
    )
    html_doc = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
        f"<script>{PARENT_SCRIPT}</script>{prelude}</body></html>"
    )
    if hasattr(st, "iframe"):
        st.iframe(html_doc, width="stretch", height=1, alt="rl-ux-bridge")
    else:  # 兼容较旧 Streamlit
        components.html(f"<script>{PARENT_SCRIPT}</script>{prelude}", height=0, scrolling=False)


# ---------------------------------------------------------------------------
# HTML 片段
# ---------------------------------------------------------------------------
def kpi_grid_html(cards: list[dict]) -> str:
    """cards: label / value / unit / sub / target / value_class / delta_html"""
    out = ['<div class="rl-kpi-grid">']
    for c in cards:
        value_cls = "rl-kpi-value" + (" rl-topic" if c.get("value_class") == "topic" else "")
        unit = f"<small>{esc(c.get('unit'))}</small>" if c.get("unit") else ""
        delta = c.get("delta_html") or ""
        out.append(
            f'<button type="button" class="rl-kpi" data-scroll="{esc(c.get("target", ""))}" '
            f'aria-label="{esc(c.get("label", ""))}：{esc(c.get("label_value", c.get("value", "")))}，点击查看对应详情">'
            f'<span class="rl-kpi-label">{esc(c.get("label", ""))}</span>'
            f'<span class="{value_cls}">{esc(c.get("value", ""))}{unit}{delta}</span>'
            f'<span class="rl-kpi-sub">{c.get("sub_html", esc(c.get("sub", "")))}</span>'
            f'<span class="rl-kpi-cta">查看详情 ↓</span>'
            f"</button>"
        )
    out.append("</div>")
    return "".join(out)


def efficiency_strip_html(*, n: int, actual_text: str, manual_text: str, multiple_text: str, mode: str) -> str:
    note = (
        "规则降级模式不调用大模型，耗时极短；LLM 模式按真实调用耗时计算。"
        if mode != "llm"
        else "按本次真实调用耗时计算（人工按每条 30 秒预估）。"
    )
    return (
        '<div class="rl-eff-strip">'
        f"<span><b>效率对比</b>（人工按每条 30 秒预估）</span>"
        f"<span>{n} 条 · 人工预估 <b>{esc(manual_text)}</b></span>"
        f"<span>工具耗时 <b>{esc(actual_text)}</b></span>"
        f"<span>提效 <b>{esc(multiple_text)}</b></span>"
        f'<span class="rl-eff-note">{esc(note)}</span>'
        "</div>"
    )


def empty_state_html(text: str, hint: str = "") -> str:
    hint_html = f"（{esc(hint)}）" if hint else ""
    return (
        '<div class="rl-empty">'
        '<svg viewBox="0 0 24 24" fill="none" stroke-width="1.7" stroke-linecap="round">'
        '<circle cx="12" cy="12" r="9"></circle><path d="M12 7.5v5.5"></path>'
        '<circle cx="12" cy="16.4" r=".7" fill="currentColor" stroke="none"></circle></svg>'
        f"<span>{esc(text)}{hint_html}</span></div>"
    )


def _short_range(start: str, end: str) -> str:
    if start[:4] == end[:4] and start[:4]:
        return f"{start[5:]} ~ {end[5:]}"
    return f"{start} ~ {end}"


def _delta_span(delta: float, *, higher_is_better: bool, unit: str = "pp") -> str:
    if abs(delta) < 0.05:
        cls, txt = "flat", f"持平 0.0{unit}"
    else:
        good = delta > 0 if higher_is_better else delta < 0
        cls = "good" if good else "bad"
        txt = f"{delta:+.1f}{unit}"
    return f'<span class="rl-cmp-delta {cls}">{esc(txt)}</span>'


def period_compare_html(cmp: dict) -> str:
    """周期对比卡片：结论 + 三组指标变化 + 负面增减主题。"""
    if not cmp.get("available"):
        return empty_state_html("周期对比不可用", str(cmp.get("reason", "所选区间数据不足")))
    base, cur = cmp["base"], cmp["current"]
    verdict = str(cmp.get("verdict", "基本持平"))
    v_cls = {"改善": "good", "走弱": "bad"}.get(verdict, "flat")
    icon = {"改善": "↑", "走弱": "↓"}.get(verdict, "→")

    def metric(label: str, base_val: str, cur_val: str, delta_html: str) -> str:
        return (
            '<div class="rl-cmp-metric">'
            f'<span class="rl-cmp-label">{esc(label)}</span>'
            f'<span class="rl-cmp-value">{esc(base_val)} <i>→</i> {esc(cur_val)}</span>'
            f"{delta_html}</div>"
        )

    metrics = "".join(
        [
            metric(
                "好评率",
                f"{base['good_rate']}%",
                f"{cur['good_rate']}%",
                _delta_span(float(cmp.get("delta_good_pp", 0.0)), higher_is_better=True),
            ),
            metric(
                "负面率",
                f"{base['neg_rate']}%",
                f"{cur['neg_rate']}%",
                _delta_span(float(cmp.get("delta_neg_pp", 0.0)), higher_is_better=False),
            ),
            metric(
                "负面条数",
                f"{int(base['negative'])} 条",
                f"{int(cur['negative'])} 条",
                _delta_span(float(cmp.get("delta_negative", 0)), higher_is_better=False, unit=" 条"),
            ),
        ]
    )
    worse = "、".join(f"{esc(r['topic'])}（{int(r['delta_negative']):+d}）" for r in cmp.get("top_worsen", [])) or "无"
    better = "、".join(f"{esc(r['topic'])}（{int(r['delta_negative']):+d}）" for r in cmp.get("top_improve", [])) or "无"
    return (
        '<div class="rl-cmp">'
        '<div class="rl-cmp-head">'
        f'<span class="rl-cmp-pill {v_cls}">{icon} 口碑{esc(verdict)}</span>'
        f'<span class="rl-cmp-range">当前期 {esc(_short_range(cur["start"], cur["end"]))} · {int(cur["n"])} 条'
        f'<i>vs</i>基准期 {esc(_short_range(base["start"], base["end"]))} · {int(base["n"])} 条</span>'
        "</div>"
        f'<div class="rl-cmp-metrics">{metrics}</div>'
        '<div class="rl-cmp-topics">'
        f'<span class="rl-cmp-worse"><b>负面增加</b> {worse}</span>'
        f'<span class="rl-cmp-better"><b>负面减少</b> {better}</span>'
        "</div></div>"
    )


def _snippet_html(s: dict) -> str:
    senti_cls = SENT_CLS.get(s.get("senti_key", ""), "neu")
    senti_label = s.get("senti_label", "中性")
    return (
        '<div class="rl-snippet">'
        '<div class="rl-snippet-meta">'
        f'<b>{esc(s.get("review_id", ""))}</b>'
        f'<span>{esc(s.get("date", "") or "无日期")}</span>'
        f'<span class="rl-badge {senti_cls}">{esc(senti_label)}</span>'
        "</div>"
        f'<div class="rl-snippet-text">{s.get("content_html", "")}</div>'
        '<div class="rl-snippet-foot">'
        f'<button type="button" class="rl-copy" data-copy="{esc(s.get("copy_text", ""))}">复制原文</button>'
        "</div></div>"
    )


def summary_table_html(rows: list[dict], snippets_by_topic: dict[str, list[dict]], selected_topic: str | None = None) -> str:
    """高频观点摘要表：表头排序（提及次数 / 负面数）、行内展开原文、列宽拖拽。"""
    head = (
        '<div class="rl-table-wrap"><table class="rl-table" id="rl-summary-table">'
        "<colgroup>"
        '<col style="width:15%"><col style="width:9%"><col style="width:9%">'
        '<col style="width:44%"><col style="width:12%"><col style="width:11%">'
        "</colgroup><thead><tr>"
        '<th scope="col">主题<span class="rl-resizer" title="拖拽调整列宽"></span></th>'
        '<th scope="col">分组<span class="rl-resizer" title="拖拽调整列宽"></span></th>'
        '<th scope="col">情感倾向<span class="rl-resizer" title="拖拽调整列宽"></span></th>'
        '<th scope="col">核心观点摘要<span class="rl-resizer" title="拖拽调整列宽"></span></th>'
        '<th scope="col" class="rl-num"><button type="button" class="rl-sort" data-sort="mentions" data-dir="desc" aria-sort="descending">'
        '提及次数 <span class="rl-arrow">↓</span></button><span class="rl-resizer" title="拖拽调整列宽"></span></th>'
        '<th scope="col" class="rl-num"><button type="button" class="rl-sort" data-sort="negative" aria-sort="none">'
        '负面数 <span class="rl-arrow">↕</span></button><span class="rl-resizer" title="拖拽调整列宽"></span></th>'
        "</tr></thead><tbody>"
    )
    body: list[str] = []
    for i, row in enumerate(rows):
        topic = str(row.get("topic", ""))
        rid = f"r{i}"
        senti_cls = row.get("senti_cls", "neu")
        senti_label = row.get("senti_label", "中性")
        active_cls = " is-active" if selected_topic and topic == selected_topic else ""
        snippets = snippets_by_topic.get(topic) or []
        if snippets:
            snip_html = '<div class="rl-detail-title">原文片段（最多展示 2 条，可在下方按主题查看全部）</div>' + "".join(
                _snippet_html(s) for s in snippets
            )
        else:
            snip_html = '<div class="rl-detail-title">该主题暂无可展示的原文片段</div>'
        body.append(
            f'<tr class="rl-row-main row-{esc(senti_cls)}{active_cls}" data-row-id="{rid}" data-topic="{esc(topic)}" '
            f'data-mentions="{int(row.get("mentions", 0))}" data-negative="{int(row.get("negative", 0))}" '
            f'aria-expanded="false" title="点击展开原文片段">'
            f'<td><span class="rl-chevron">›</span><span class="rl-topic-cell">{esc(topic)}</span></td>'
            f"<td>{esc(row.get('group', ''))}</td>"
            f'<td><span class="rl-badge {senti_cls}">{esc(senti_label)}</span></td>'
            f"<td>{esc(row.get('summary', ''))}</td>"
            f'<td class="rl-num">{int(row.get("mentions", 0))}</td>'
            f'<td class="rl-num">{int(row.get("negative", 0))}</td>'
            "</tr>"
            f'<tr class="rl-detail-row" data-detail-for="{rid}" hidden><td colspan="6">{snip_html}</td></tr>'
        )
    return head + "".join(body) + "</tbody></table></div>"


def insight_brief_html(brief: dict) -> str:
    """L1 智能舆情洞察摘要卡片：风险告警条 + 3–5 条编号业务结论。"""
    source = str(brief.get("source", "rule"))
    pending = bool(brief.get("_pending"))
    src_label = {"llm": "大模型生成", "rule": "规则引擎", "rule_fallback": "规则兜底"}.get(source, "规则引擎")
    if pending:
        src_label = "规则引擎 · 大模型解读生成中"
    scope = esc(brief.get("scope", "全部评论"))
    alert = brief.get("alert")
    alert_html = ""
    if isinstance(alert, dict) and str(alert.get("title") or "").strip():
        alert_html = (
            '<div class="rl-insight-alert"><span class="rl-dot"></span><div>'
            f"<b>风险告警 · {esc(alert.get('title', ''))}</b>"
            f"<span>{esc(alert.get('text', ''))}</span></div></div>"
        )
    items: list[str] = []
    for b in brief.get("bullets", []) or []:
        tone = str(b.get("tone", "info"))
        if tone not in ("info", "risk", "good", "action"):
            tone = "info"
        items.append(
            f'<li class="tone-{tone}"><span class="rl-insight-tag">{esc(b.get("tag", "洞察"))}</span>'
            f'<div class="rl-insight-body"><b>{esc(b.get("title", ""))}</b>'
            f'<p>{esc(b.get("text", ""))}</p></div></li>'
        )
    note = str(brief.get("warning") or "").strip() or "结论基于当前筛选范围的统计与原文证据自动生成，点击指标卡可下钻对应模块。"
    if pending:
        note = "首屏先展示规则引擎结果，大模型版生成后会自动替换（无需刷新页面）。"
    scope_cls = "rl-insight-scope rl-insight-scope-pending" if pending else "rl-insight-scope"
    return (
        '<section class="rl-insight">'
        '<div class="rl-insight-head">'
        '<span class="rl-insight-kicker">智能舆情洞察摘要</span>'
        f'<span class="{scope_cls}">{esc(scope)} · {esc(src_label)}</span>'
        "</div>"
        f"{alert_html}"
        f'<ul class="rl-insight-list">{"".join(items)}</ul>'
        f'<div class="rl-insight-note">{esc(note)}</div>'
        "</section>"
    )


def chart_takeaway_html(text: str) -> str:
    """图表结论句：贴在图表上方的一行「结论」，数据驱动、可扫描。"""
    value = str(text or "").strip()
    if not value:
        return ""
    return (
        '<div class="rl-takeaway"><span class="rl-takeaway-tag">结论</span>'
        f'<span class="rl-takeaway-text">{esc(value)}</span></div>'
    )


def priority_list_html(
    items: list[dict], selected_topic: str | None = None, baseline_rate: float | None = None
) -> str:
    """L3 负面痛点业务优先级列表：阻断型 > 体验型 > 建议型，附原声与建议动作。

    指标带分母（负面 / 提及）并与整体负面率基线对比，避免小样本比例被过度解读。
    """
    if not items:
        return empty_state_html("当前筛选下暂无负面痛点", "调整情感或时间筛选后查看")
    tier_cls = {"阻断型": "block", "体验型": "exp", "建议型": "sug"}
    rows: list[str] = []
    for i, item in enumerate(items, start=1):
        topic = str(item.get("topic", ""))
        tier = str(item.get("tier", "体验型"))
        cls = f"rl-pri-item{' is-top' if i == 1 else ''}{' is-active' if selected_topic == topic else ''}"
        quotes = item.get("quotes") or []
        quote_html = ""
        if quotes:
            q0 = quotes[0]
            quote_html = (
                '<div class="rl-pri-quote">用户原声：'
                f"『{esc(str(q0.get('quote', ''))[:46])}』"
                f"<span class='rl-sub'>{esc(str(q0.get('comment_id', '')))}</span></div>"
            )
        negative = int(item.get("negative", 0))
        mentions = int(item.get("mentions", 0))
        neg_rate = float(item.get("neg_rate", 0))
        meta = (
            f"负面 {negative} 条 · 负面提及率 {item.get('neg_rate', 0)}%（{negative}/{mentions}）"
            f" · 优先级分 {int(item.get('priority_score', 0))}"
        )
        if baseline_rate is not None:
            delta = round(neg_rate - float(baseline_rate), 1)
            if delta > 0:
                meta += f' · <span class="rl-pri-above">高于基线 +{delta}pp</span>'
            elif delta < 0:
                meta += f' · <span class="rl-pri-below">低于基线 {delta}pp</span>'
        rows.append(
            f'<div class="{cls}" data-pri-topic="{esc(topic)}" data-tier="{esc(tier)}">'
            f'<div class="rl-pri-rank">{i:02d}</div><div class="rl-pri-body">'
            '<div class="rl-pri-head">'
            f'<span class="rl-tier {tier_cls.get(tier, "exp")}">{esc(tier)}</span>'
            f'<span class="rl-pri-topic">{esc(topic)}</span>'
            f'<span class="rl-pri-meta">{meta}</span>'
            "</div>"
            f"{quote_html}"
            f'<div class="rl-pri-action"><b>建议动作：</b>{esc(item.get("action", ""))}</div>'
            "</div></div>"
        )
    return f'<div class="rl-pri-list">{"".join(rows)}</div>'


def topic_drawer_html(detail: dict, keywords: list[str] | None = None) -> str:
    """右侧主题洞察抽屉内容：情感分布条 + 核心观点 + 正负典型原声 + 建议动作。"""
    topic = str(detail.get("topic", ""))
    tier = str(detail.get("tier", "体验型"))
    tier_cls = {"阻断型": "block", "体验型": "exp", "建议型": "sug"}.get(tier, "exp")
    mentions = max(1, int(detail.get("mentions", 0) or 0))
    pos, neu, neg = int(detail.get("positive", 0)), int(detail.get("neutral", 0)), int(detail.get("negative", 0))
    pos_w, neu_w, neg_w = pos / mentions * 100, neu / mentions * 100, neg / mentions * 100

    def quote_html(q: dict, kind: str) -> str:
        ev = str(q.get("quote", ""))
        text_html = highlight_text(ev, [ev] if ev else None, keywords or [])
        return (
            f'<div class="rl-drawer-quote {kind}"><small>{esc(q.get("comment_id", ""))}</small>'
            f"{text_html}</div>"
        )

    neg_quotes = "".join(quote_html(q, "neg") for q in (detail.get("negative_quotes") or [])[:2])
    pos_quotes = "".join(quote_html(q, "pos") for q in (detail.get("positive_quotes") or [])[:2])
    return (
        '<div class="rl-drawer-head"><div>'
        f'<div class="rl-drawer-title">{esc(topic)} <span class="rl-tier {tier_cls}">{esc(tier)}</span></div>'
        f'<div class="rl-drawer-sub">{esc(detail.get("group", ""))} · 优先级分 {int(detail.get("priority_score", 0))} · 负面提及率 {detail.get("neg_rate", 0)}%（{neg}/{mentions}）</div>'
        "</div></div>"
        '<div class="rl-drawer-stats">'
        f'<div class="rl-drawer-stat"><span>正向</span><b>{pos} 条</b></div>'
        f'<div class="rl-drawer-stat"><span>中性</span><b>{neu} 条</b></div>'
        f'<div class="rl-drawer-stat"><span>负向</span><b>{neg} 条</b></div>'
        "</div>"
        f'<div class="rl-drawer-senti-bar" title="正向 / 中性 / 负向占比">'
        f'<i style="width:{pos_w:.1f}%;background:#22C55E"></i>'
        f'<i style="width:{neu_w:.1f}%;background:#94A3B8"></i>'
        f'<i style="width:{neg_w:.1f}%;background:#EF4444"></i></div>'
        '<div class="rl-drawer-section">核心观点</div>'
        f'<div class="rl-drawer-quote">{esc(detail.get("summary", ""))}</div>'
        + (f'<div class="rl-drawer-section">负面典型原声</div>{neg_quotes}' if neg_quotes else "")
        + (f'<div class="rl-drawer-section">正向典型原声</div>{pos_quotes}' if pos_quotes else "")
        + f'<div class="rl-drawer-section">建议动作</div><div class="rl-drawer-action">{esc(detail.get("action", ""))}</div>'
    )


def demo_notice_html(*, n_rows: int, scenario_name: str) -> str:
    """看板示例数据状态条：身份徽章 + 一句"不是你的数据" + 次级降级说明。
    运行时由 st.warning 承载，故样式走 .rl-demo-notice 覆盖在 stAlert 之上。"""
    return (
        '<div class="rl-demo-notice">'
        '<div class="rl-demo-top">'
        '<span class="rl-demo-badge">示例数据</span>'
        '<b class="rl-demo-title">当前看的不是你的评论</b>'
        f'<span class="rl-demo-count">{esc(scenario_name)} · 内置 {int(n_rows)} 条合成示例</span>'
        "</div>"
        '<div class="rl-demo-sub">这是用于演示的内置数据，不代表你的真实口碑。'
        '想看自己的数据，可上传 CSV / Excel 或直接粘贴评论。</div>'
        "</div>"
    )


def import_header_html(*, current_label: str, pending: bool) -> str:
    """数据导入工作台页头：左标题 + 一句任务说明，右当前看板状态胶囊。"""
    chip_cls = "rl-import-chip is-pending" if pending else "rl-import-chip"
    return (
        '<div class="rl-import-head"><div>'
        '<div class="rl-import-title" role="heading" aria-level="2">数据导入</div>'
        '<p class="rl-import-sub">上传你的评论数据，字段与清洗结果会自动识别；核对无误后点击「开始分析」即可替换当前看板。</p>'
        f"</div><span class=\"{chip_cls}\">{esc(current_label)}</span></div>"
    )


def import_receipt_html(title: str, bits: list[str], sub: str) -> str:
    """上传 / 粘贴完成后的绿色回执（文件名 · 大小 · 行数 · 列数）。"""
    meta = " · ".join(esc(str(b)) for b in bits if str(b))
    meta_html = f' <span class="rl-receipt-meta">· {meta}</span>' if meta else ""
    return (
        '<div class="rl-receipt">'
        f'<div class="rl-receipt-main"><b>{esc(title)}</b>{meta_html}</div>'
        f'<div class="rl-receipt-sub">{esc(sub)}</div>'
        "</div>"
    )


def import_mapping_summary_html(items: list[dict], *, badge: str, tone: str) -> str:
    """字段映射两行摘要：标题 + 状态徽章 + 只读映射 chips（正常路径无需展开）。"""
    tone_cls = tone if tone in ("ok", "edit", "err", "warn", "plain") else "plain"
    chips: list[str] = []
    for item in items:
        label = str(item.get("label", "")) + (" *" if item.get("required") else "")
        col = item.get("column")
        if col:
            chips.append(f'<span class="rl-map-item"><em>{esc(label)}</em> ← {esc(str(col))}</span>')
        else:
            hint = "未匹配（必填）" if item.get("required") else "未匹配（可留空）"
            chips.append(f'<span class="rl-map-item is-missing"><em>{esc(label)}</em> ← {esc(hint)}</span>')
    return (
        '<div class="rl-check-row">'
        '<div class="rl-check-head">'
        '<span class="rl-check-title">字段映射</span>'
        f'<span class="rl-imp-badge {tone_cls}">{esc(badge)}</span>'
        "</div>"
        f'<div class="rl-check-line">{"".join(chips)}</div>'
        "</div>"
    )


def import_clean_summary_html(report: dict) -> tuple[str, bool]:
    """清洗结果一行摘要；返回 (html, 是否建议默认展开明细)。"""
    kept = int(report.get("kept", 0) or 0)
    raw = int(report.get("raw_rows", 0) or 0)
    dropped = int(report.get("dropped_total", 0) or 0)
    dup = int(report.get("dropped_duplicate", 0) or 0)
    bad_ratings = int(report.get("bad_ratings", 0) or 0)
    has_date = bool(report.get("has_date"))
    keep_rate = float(report.get("keep_rate", 0.0) or 0.0)
    if dropped > 0 or dup > 0:
        tone, badge = "warn", "有过滤 / 去重"
        line = (
            f"有效 {kept} / 原始 {raw} 条 · 过滤 {dropped} 条 · 去重删除 {dup} 条 · 保留率 {keep_rate:.1f}%"
        )
        expand = True
    elif bad_ratings > 0:
        tone, badge = "warn", "部分字段已置空"
        line = f"{kept} 条全部有效 · 过滤 0 · 去重 0；评分越界 {bad_ratings} 条已置空"
        expand = True
    elif not has_date:
        tone, badge = "plain", "未识别到时间列"
        line = f"{kept} 条全部有效 · 过滤 0 · 去重 0；缺少评论时间，趋势与周期对比将跳过"
        expand = False
    else:
        tone, badge = "ok", "通过"
        line = f"{kept} 条全部有效 · 过滤 {dropped} · 去重 {dup} · 保留率 {keep_rate:.1f}%"
        expand = False
    html = (
        '<div class="rl-check-row">'
        '<div class="rl-check-head">'
        '<span class="rl-check-title">清洗检查</span>'
        f'<span class="rl-imp-badge {tone}">{esc(badge)}</span>'
        "</div>"
        f'<div class="rl-check-line">{esc(line)}</div>'
        "</div>"
    )
    return html, expand


def import_dock_summary_html(*, label: str, value: str, hint: str = "") -> str:
    """吸底操作条左侧数据说明。"""
    hint_html = f'<div class="rl-dock-hint">{esc(hint)}</div>' if hint else ""
    return (
        '<div class="rl-dock-left">'
        f'<div class="rl-dock-label">{esc(label)}</div>'
        f'<div class="rl-dock-val">{esc(value)}</div>'
        f"{hint_html}</div>"
    )


def review_card_html(
    review: dict,
    aspects: list[dict],
    *,
    show_copy: bool = True,
    keywords: list[str] | None = None,
) -> str:
    """单条原文证据卡：原文证据 / 搜索关键词高亮 + 方面情感徽章 + 复制原文按钮。"""
    rid = str(review.get("review_id", ""))
    content = str(review.get("content", ""))
    evidences = [str(a.get("evidence", "")) for a in aspects if a.get("evidence")]
    senti_key = str(review.get("overall_sentiment", "neutral"))
    senti_label = SENT_CN.get(senti_key, senti_key)
    senti_cls = SENT_CLS.get(senti_key, "neu")
    content_html = highlight_text(content, evidences, keywords)
    copy_btn = (
        f'<button type="button" class="rl-copy" data-copy="{esc(content)}">复制原文</button>'
        if show_copy
        else ""
    )
    conf = review.get("confidence", "-")
    calibrated_badge = '<span class="rl-badge cal">已人工校准</span>' if review.get("calibrated") else ""
    head = (
        '<div class="rl-review-head">'
        f'<span class="rl-review-id">{esc(rid)}</span>'
        f'<span>{esc(review.get("date", "") or "无日期")}</span>'
        f'<span class="rl-badge {senti_cls}">AI 整体判定：{esc(senti_label)}</span>'
        f"{calibrated_badge}"
        f"<span>置信度 {esc(conf)}</span>"
        f"{copy_btn}</div>"
    )
    summary = str(review.get("summary", "") or "").strip()
    summary_html = (
        f'<div class="rl-review-summary">AI 摘要：{highlight_text(summary, None, keywords)}</div>' if summary else ""
    )
    chips = []
    for a in aspects:
        a_senti = str(a.get("sentiment", "neutral"))
        a_cn = SENT_CN.get(a_senti, a_senti)
        a_cls = SENT_CLS.get(a_senti, "neu")
        urgency = str(a.get("urgency", "low"))
        ev = str(a.get("evidence", "") or "").strip()
        if a.get("manual"):
            ev_part = '<span class="rl-manual">人工校准</span>'
        else:
            ev_part = f"「{esc(ev)}」" if ev else "（无片段）"
        chips.append(
            f'<span class="rl-ev-chip">{ev_part} '
            f'<span class="rl-badge {a_cls}">{esc(a_cn)}</span> 紧急度 {esc(urgency)} · 置信度 {esc(a.get("confidence", "-"))}</span>'
        )
    evidence_html = (
        '<div class="rl-review-evidence"><span class="rl-ev-label">方面级证据</span>' + "".join(chips) + "</div>"
        if chips
        else ""
    )
    return (
        '<div class="rl-review-card">'
        f"{head}"
        f'<div class="rl-review-text">{content_html}</div>'
        f"{summary_html}{evidence_html}</div>"
    )
