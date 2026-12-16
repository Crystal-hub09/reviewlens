"""ReviewLens · 口碑透镜 — Streamlit 入口。

主区 4 个功能区（横向单选导航，便于分析完成后自动切回看板）：
  1. 核心看板（默认）：KPI + 环比/异常预警 + 四图 + 高频观点摘要 + 主题下钻原文
  2. 数据与标签：上传/示例、字段映射、清洗报告、开始分析（进度/失败跳过）、标签体系
  3. 溯源质检：筛选原评、人工一致率与混淆矩阵、现场抽标 20 条、CSV 导出
  4. AI 行动中心：口碑周报、优先级任务清单、痛点话术/需求/安抚文案、完整 Markdown 报告

约定：UI 层不写业务计算，全部调用 cleaning / pipeline / analytics / evaluation / insights / export。
"""

from __future__ import annotations

import json
import random
import traceback
from collections import defaultdict

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from analytics import (
    LOW_CONFIDENCE_THRESHOLD,
    analyze,
    format_seconds,
    load_demo_result,
    norm_sentiment_mode,
)
from cleaning import (
    NO_COLUMN,
    CleaningError,
    clean_reviews,
    guess_mapping,
    load_demo_reviews,
    read_csv_bytes,
    report_steps,
)
from config import (
    PROMPT_VERSION,
    batch_size,
    get_llm_config,
    load_scenario_config,
    load_taxonomy,
    taxonomy_tags,
)
from evaluation import (
    CN_TO_KEY,
    SENT_CN,
    confusion_dataframe,
    evaluate,
    evaluate_live,
    load_golden,
    split_aspects,
)
from export import (
    aspects_csv_bytes,
    build_markdown_report,
    failed_dataframe,
    markdown_bytes,
    reviews_csv_bytes,
    tasks_csv_bytes,
)
from insights import (
    CN_TO_STATUS,
    STATUS_CN,
    generate_action_text,
    generate_theme_summaries,
    generate_weekly_report,
)
from insights import build_tasks as make_tasks
from llm_client import LLMClient, LLMError
from pipeline import run_analysis
from prompts import ACTION_TYPES
from storage import Storage

st.set_page_config(
    page_title="ReviewLens · 口碑透镜",
    layout="wide",
    initial_sidebar_state="expanded",
)

SCENARIO_CFG = load_scenario_config()
SCENARIOS: dict = SCENARIO_CFG["scenarios"]
DEFAULT_SCENARIO: str = SCENARIO_CFG["default_scenario"]
CANONICAL_FIELDS: list[dict] = SCENARIO_CFG["canonical_fields"]
DEMO_FIELD_MAPPING: dict = SCENARIO_CFG["demo_field_mapping"]
TAXONOMY = load_taxonomy()

SENTIMENT_THREE = "三分类（正向 / 中性 / 负向）"
SENTIMENT_TWO = "二分类（好评 / 差评）"
NAV_DASH, NAV_DATA, NAV_QUALITY, NAV_ACTIONS = "核心看板", "数据与标签", "溯源质检", "AI 行动中心"
NAV_OPTIONS = [NAV_DASH, NAV_DATA, NAV_QUALITY, NAV_ACTIONS]

COLOR_POS = "#2E7D32"
COLOR_NEU = "#8A8F98"
COLOR_NEG = "#C62828"
COLOR_ACCENT = "#2F5D8A"

OUTPUT_KEYS = [
    "weekly_report",
    "action_results",
    "theme_summaries",
    "live_eval_result",
    "live_sample_sig",
    "live_editor_version",
    "golden_eval",
    "_analysis",
    "_analysis_key",
]


# ---------------------------------------------------------------------------
# 状态管理
# ---------------------------------------------------------------------------
def _storage() -> Storage:
    if "storage" not in st.session_state:
        st.session_state.storage = Storage()
    return st.session_state.storage


def _clear_mapping_keys() -> None:
    for key in [k for k in st.session_state.keys() if str(k).startswith("map_")]:
        del st.session_state[key]


def _reset_outputs() -> None:
    """清空由当前分析结果派生的生成类内容（换数据/重跑时调用）。"""
    for key in OUTPUT_KEYS:
        st.session_state.pop(key, None)


def _load_demo(scenario_key: str) -> None:
    """切场景 / 重新加载示例：载入示例数据、清洗结果与预计算 payload。"""
    st.session_state.scenario_key = scenario_key
    st.session_state.source = "demo"
    st.session_state.raw_df = load_demo_reviews(scenario_key)
    st.session_state.upload_sig = None
    st.session_state.uploader_version = int(st.session_state.get("uploader_version", 0)) + 1
    _clear_mapping_keys()
    for field in CANONICAL_FIELDS:
        st.session_state[f"map_{scenario_key}_{field['key']}"] = field["key"]

    try:
        clean_df, report = clean_reviews(st.session_state.raw_df, DEMO_FIELD_MAPPING)
        st.session_state.clean_df = clean_df
        st.session_state.clean_report = report
    except CleaningError:
        st.session_state.clean_df = None
        st.session_state.clean_report = None

    payload = load_demo_result(scenario_key)
    if payload is None and st.session_state.clean_df is not None:
        # 预计算文件缺失时：即时用规则降级跑一遍，保证首屏永远有看板
        try:
            payload = run_analysis(
                st.session_state.clean_df,
                scenario_key,
                llm_config={"api_key": "", "model": "rule-engine"},
                storage=_storage(),
                params={"sentiment_mode": "three", "top_n": int(st.session_state.get("top_n", 10))},
                source="demo",
            )
        except Exception:
            traceback.print_exc()
            payload = None
    st.session_state.result_payload = payload
    st.session_state.result_source = "demo_precomputed" if payload is not None else None
    _reset_outputs()


def _on_scenario_change() -> None:
    _load_demo(st.session_state.scenario_key)


def _on_reload_demo() -> None:
    _load_demo(st.session_state.scenario_key)


def _init_state() -> None:
    if "scenario_key" in st.session_state:
        return
    st.session_state.sentiment_mode = SENTIMENT_THREE
    st.session_state.top_n = "10"
    st.session_state.uploader_version = 0
    st.session_state.nav = NAV_DASH
    st.session_state.storage = Storage()
    st.session_state.scenario_key = DEFAULT_SCENARIO
    _load_demo(DEFAULT_SCENARIO)


_init_state()


def _get_analysis() -> dict | None:
    """从当前 payload 计算看板指标（带会话内缓存，参数变化自动重算，不调 LLM）。"""
    payload = st.session_state.get("result_payload")
    if not payload:
        return None
    mode = norm_sentiment_mode(st.session_state.sentiment_mode)
    top_n = int(st.session_state.top_n)
    key = (payload.get("meta", {}).get("run_id"), mode, top_n)
    if st.session_state.get("_analysis_key") != key or "_analysis" not in st.session_state:
        st.session_state._analysis = analyze(payload, sentiment_mode=mode, top_n=top_n)
        st.session_state["_analysis_key"] = key
    return st.session_state._analysis


def _get_tasks(analysis: dict, payload: dict) -> list[dict]:
    run_id = str(analysis["meta"].get("run_id", "demo"))
    return make_tasks(analysis, payload, _storage().get_tasks(run_id))


def _get_golden_eval(analysis: dict, payload: dict) -> dict:
    key = f"{analysis['meta'].get('run_id')}:{analysis['kpis']['n_valid']}"
    cache = st.session_state.get("golden_eval")
    if isinstance(cache, dict) and cache.get("key") == key:
        return cache["value"]
    value = evaluate(payload, load_golden(st.session_state.scenario_key))
    st.session_state.golden_eval = {"key": key, "value": value}
    return value


def _build_report(analysis: dict | None, payload: dict | None) -> str:
    if analysis is None or payload is None:
        return ""
    return build_markdown_report(
        analysis=analysis,
        payload=payload,
        weekly_report=st.session_state.get("weekly_report"),
        tasks=_get_tasks(analysis, payload),
        action_results=st.session_state.get("action_results"),
        golden_eval=_get_golden_eval(analysis, payload),
        live_eval=st.session_state.get("live_eval_result"),
    )


def _mode_banner(analysis: dict) -> None:
    """规则降级 / 预计算示例必须明确标注，避免把规则结果误认为大模型结果。"""
    if analysis["meta"].get("mode") == "llm":
        return
    if analysis["meta"].get("fallback_from") == "llm":
        st.error(
            f"大模型调用全部失败（{analysis['meta'].get('llm_failure_count', analysis['kpis']['n_skipped'])} 条均未成功），"
            "已自动切换为规则降级模式并展示规则结果；请检查 LLM_API_KEY / 网络 / 模型名后重新分析。"
        )
        return
    if st.session_state.get("result_source") == "demo_precomputed":
        st.warning(
            "当前展示示例数据的预计算结果，由规则降级引擎生成（未配置 LLM_API_KEY），非大模型结果。"
            "配置 Key 后在「数据与标签」点击「开始分析」即可切换为大模型抽取。"
        )
    else:
        st.warning("当前为规则降级模式（未配置 LLM_API_KEY），非大模型抽取结果；规则模式置信度上限 0.5。")


def _fmt_pct(value: float) -> str:
    return f"{value:.1f}%"


def _fmt_multiple(multiple: float) -> str:
    if multiple >= 1000:
        return "> 999×"
    return f"{multiple:,.1f}×"


# ---------------------------------------------------------------------------
# 侧边栏 / 顶栏
# ---------------------------------------------------------------------------
def render_sidebar() -> None:
    with st.sidebar:
        st.subheader("分析参数配置")
        st.radio(
            "情感分类粒度",
            [SENTIMENT_THREE, SENTIMENT_TWO],
            key="sentiment_mode",
            help="二分类口径：好评 = 正向 + 中性，差评 = 负向；只改变统计与展示，不重跑大模型。",
        )
        st.caption("二分类口径：好评 = 正向 + 中性，差评 = 负向。")
        st.selectbox(
            "主题展示数量",
            ["5", "10", "20"],
            format_func=lambda x: f"TOP {x}",
            key="top_n",
            help="只影响图表与表格的展示截断，不重跑大模型；完整主题统计始终按固定标签枚举计算。",
        )
        st.caption("参数修改后立即生效（重新统计，不重跑大模型）。")

        st.divider()
        with st.expander("口径说明", expanded=False):
            st.markdown(
                "- **有效评论数**：成功完成抽取的评论条数；失败跳过的不计入。\n"
                "- **好评率**：正向条数 / 有效评论数（中性不计入分子；二分类时好评 = 正向 + 中性）。\n"
                "- **主题提及数**：提及该主题的去重评论条数，同一评论重复提及算 1 条。\n"
                "- **负面提及率**：该主题负面条数 / 主题提及数。\n"
                "- **环比**：按时间排序后前后各 50% 时段对比，两段各 ≥ 30 条才计算。\n"
                "- **异常检测**：按日负面率对比基线（当日-28 天 ~ 当日-7 天均值），z ≥ 2 且升幅 ≥ 10pp 且当日样本 ≥ 5。\n"
                "- **优先级分**：负面最高紧急度权重（高 100 / 中 50 / 低 10）+ min(负面条数, 10) × 4 + 负面提及率 × 20。\n"
                "- **提效倍数**：人工预估（每条 30 秒 × 有效条数）/ 工具实际耗时。\n"
                "- **一致率**：AI 结果与人工标注一致的条数 / 已标注条数。"
            )

        st.divider()
        llm = get_llm_config()
        st.caption(f"Prompt 版本：{PROMPT_VERSION}")
        try:
            st.caption(f"存储模式：{_storage().mode}（缓存与任务状态）")
        except Exception:
            pass
        st.caption("LLM：" + (f"`{llm['model']}` 已配置" if llm["configured"] else "未配置 Key（规则降级模式）"))


def render_header(analysis: dict | None, payload: dict | None) -> None:
    llm = get_llm_config()
    st.title("ReviewLens · 口碑透镜")
    st.caption("AI 用户口碑评论洞察工作台 —— 每条结论都能追到原文，每一步 AI 输出都能被校验。")

    col_scene, col_source, col_mode, col_export = st.columns([1.25, 1.45, 1.05, 0.9], vertical_alignment="bottom")
    with col_scene:
        st.selectbox(
            "场景预设",
            list(SCENARIOS.keys()),
            format_func=lambda k: SCENARIOS[k]["name"],
            key="scenario_key",
            on_change=_on_scenario_change,
        )
    with col_source:
        source_text = "示例数据（合成）" if st.session_state.get("source") == "demo" else "上传数据"
        raw_n = len(st.session_state.get("raw_df", []))
        st.markdown(
            f"**数据来源**<br>`{source_text}` · 原始 {raw_n} 条", unsafe_allow_html=True
        )
    with col_mode:
        if analysis is not None:
            meta = analysis["meta"]
            mode_text = f"大模型：{meta.get('model', '-')}" if meta.get("mode") == "llm" else "规则降级（无 Key）"
        elif llm["configured"]:
            mode_text = f"待分析 · LLM：{llm['model']}"
        else:
            mode_text = "待分析 · 未配置 Key"
        st.markdown(f"**运行模式**<br>`{mode_text}`", unsafe_allow_html=True)
    with col_export:
        report = _build_report(analysis, payload)
        st.download_button(
            "导出报告 (MD)",
            data=markdown_bytes(report) if report else b"",
            file_name=f"reviewlens_report_{st.session_state.get('scenario_key', 'demo')}.md",
            mime="text/markdown",
            width="stretch",
            disabled=not report,
            help="合并看板结论、周报、任务清单与数据附录的完整 Markdown 报告",
        )


# ---------------------------------------------------------------------------
# 图表
# ---------------------------------------------------------------------------
def _base_layout(fig: go.Figure, height: int = 330) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=24, t=12, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(size=12),
        showlegend=False,
    )
    return fig


def _chart_sentiment(sentiment: dict) -> go.Figure:
    fig = go.Figure(
        go.Pie(
            labels=sentiment["labels"],
            values=sentiment["counts"],
            hole=0.55,
            sort=False,
            direction="clockwise",
            marker=dict(colors=sentiment["colors"], line=dict(color="#FFFFFF", width=2)),
            texttemplate="%{label}<br>%{percent}",
            textposition="outside",
            hovertemplate="%{label}：%{value} 条（%{percent}）<extra></extra>",
        )
    )
    fig.update_layout(legend=dict(orientation="h", yanchor="bottom", y=-0.12, xanchor="center", x=0.5))
    _base_layout(fig)
    fig.update_layout(showlegend=True, legend=dict(orientation="h", yanchor="bottom", y=-0.14, xanchor="center", x=0.5))
    return fig


def _chart_themes(themes_top: list[dict]) -> go.Figure:
    ordered = list(reversed(themes_top))
    topics = [t["topic"] for t in ordered]
    vals = [t["mentions"] for t in ordered]
    custom = [[t["negative"], t["neg_rate"], t["priority_score"], t["positive"]] for t in ordered]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=topics,
            orientation="h",
            marker_color=COLOR_ACCENT,
            text=vals,
            textposition="outside",
            cliponaxis=False,
            customdata=custom,
            hovertemplate="%{y}<br>提及 %{x} 条（正向 %{customdata[3]} / 负面 %{customdata[0]}）<br>"
            "负面提及率 %{customdata[1]}% · 优先级分 %{customdata[2]}<extra></extra>",
        )
    )
    xmax = max(vals) if vals else 1
    fig.update_xaxes(range=[0, xmax * 1.18], title=None, showgrid=True, gridcolor="rgba(128,128,128,0.15)")
    fig.update_yaxes(title=None, automargin=True)
    return _base_layout(fig)


def _chart_trend(trend: dict) -> go.Figure:
    days = trend["days"]
    dates = [d["date"] for d in days]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=dates, y=[d["positive"] for d in days], name="正向条数", mode="lines+markers",
            line=dict(color=COLOR_POS, width=2), marker=dict(size=5),
            hovertemplate="%{x}<br>正向 %{y} 条<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates, y=[d["negative"] for d in days], name="负向条数", mode="lines+markers",
            line=dict(color=COLOR_NEG, width=2), marker=dict(size=5),
            hovertemplate="%{x}<br>负向 %{y} 条<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates, y=[d["neg_rate_7d"] for d in days], name="负面率7日均线(%)", mode="lines",
            line=dict(color=COLOR_NEU, width=1.5, dash="dot"),
            hovertemplate="%{x}<br>7日均线 %{y}%<extra></extra>",
        ),
        secondary_y=True,
    )
    anomalies = [d for d in days if d.get("is_anomaly")]
    if anomalies:
        fig.add_trace(
            go.Scatter(
                x=[d["date"] for d in anomalies],
                y=[d["negative"] for d in anomalies],
                name="异常日",
                mode="markers+text",
                marker=dict(color=COLOR_NEG, size=13, symbol="diamond", line=dict(color="#FFFFFF", width=1)),
                text=["异常" for _ in anomalies],
                textposition="top center",
                textfont=dict(color=COLOR_NEG, size=11),
                hovertemplate="%{x}<br>异常日：负面 %{y} 条<extra></extra>",
            ),
            secondary_y=False,
        )
    fig.update_layout(
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font=dict(size=11)),
        hovermode="x unified",
    )
    fig.update_yaxes(title_text="条数", secondary_y=False, rangemode="tozero")
    fig.update_yaxes(title_text="负面率 %", secondary_y=True, rangemode="tozero")
    fig.update_xaxes(title=None, tickangle=-30)
    return _base_layout(fig, height=340)


def _chart_pains(pains_top: list[dict]) -> go.Figure:
    ordered = list(reversed(pains_top))
    topics = [t["topic"] for t in ordered]
    vals = [t["negative"] for t in ordered]
    custom = [[t["neg_rate"], t["mentions"], t["priority_score"]] for t in ordered]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=topics,
            orientation="h",
            marker_color=COLOR_NEG,
            text=vals,
            textposition="outside",
            cliponaxis=False,
            customdata=custom,
            hovertemplate="%{y}<br>负面 %{x} 条 / 提及 %{customdata[1]} 条<br>"
            "负面提及率 %{customdata[0]}% · 优先级分 %{customdata[2]}<extra></extra>",
        )
    )
    xmax = max(vals) if vals else 1
    fig.update_xaxes(range=[0, xmax * 1.2], title=None, showgrid=True, gridcolor="rgba(128,128,128,0.15)")
    fig.update_yaxes(title=None, automargin=True)
    return _base_layout(fig)


# ---------------------------------------------------------------------------
# 导航
# ---------------------------------------------------------------------------
def _go(page: str) -> None:
    """请求跳转到指定功能区（不能直接写已实例化的 nav 控件状态）。"""
    st.session_state["_go_nav"] = page


def render_nav() -> str:
    pending = st.session_state.pop("_go_nav", None)
    if pending in NAV_OPTIONS:
        st.session_state.nav = pending
    st.markdown("---")
    nav_col, cta_col = st.columns([4.3, 1.05], vertical_alignment="center")
    with nav_col:
        page = st.radio(
            "页面导航",
            NAV_OPTIONS,
            horizontal=True,
            label_visibility="collapsed",
            key="nav",
        )
    with cta_col:
        # 全局显式入口：任何页面都能一眼看到「在哪里导入数据」
        if st.session_state.get("nav") != NAV_DATA:
            if st.button(
                "导入我的数据",
                type="primary",
                width="stretch",
                key="nav_import_cta",
                help="上传评论 CSV：跳转到「数据与标签」→「数据导入」，选文件后再点「开始分析」",
            ):
                _go(NAV_DATA)
                st.rerun()
    return page


# ---------------------------------------------------------------------------
# 功能区 1：核心看板
# ---------------------------------------------------------------------------
def render_dashboard() -> None:
    analysis = _get_analysis()
    if analysis is None:
        st.info("当前还没有分析结果。请到「数据与标签」上传评论 CSV 或加载示例数据，然后点击「开始分析」。")
        if st.button("去「数据与标签」", type="primary"):
            _go(NAV_DATA)
            st.rerun()
        return

    payload = st.session_state.result_payload
    _mode_banner(analysis)
    k = analysis["kpis"]
    q = analysis["qoq"]
    trend = analysis["trend"]

    # ---- KPI 行（4 张指标卡 + 1 张效率对比卡） ----
    c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 1.35])
    with c1:
        st.metric("有效评论数", f"{k['n_valid']} 条", help="成功完成抽取的评论条数；失败跳过的不计入")
        st.caption(f"原始 {k['n_raw']} 条 · 失败跳过 {k['n_skipped']} 条")
    with c2:
        good_help = "好评率 = 正向条数 / 有效评论数" + ("；二分类：好评 = 正向 + 中性" if k["mode"] == "two" else "（中性不计入分子）")
        st.metric(
            "整体好评率",
            f"{k['good_rate']}%",
            delta=(f"{q['good_delta_pp']:+.1f}pp 较前期" if q.get("available") else None),
            help=good_help,
        )
        st.caption("好评 = 正向 + 中性" if k["mode"] == "two" else "正向 / 有效评论数")
    with c3:
        tt = k.get("top_theme")
        st.metric("高频核心主题 TOP1", tt["topic"] if tt else "—")
        if tt:
            share = tt["mentions"] / max(k["n_valid"], 1) * 100
            st.caption(f"提及 {tt['mentions']} 条 · 占有效评论 {share:.1f}%")
    with c4:
        tp = k.get("top_pain")
        st.metric("最高发负面痛点", tp["topic"] if tp else "—")
        if tp:
            st.caption(f"负面 {tp['negative']} 条 · 负面提及率 {tp['neg_rate']}%")
        else:
            st.caption("未识别到负面痛点")
    with c5:
        eff = k["efficiency"]
        with st.container(border=True):
            st.caption("效率对比（人工按每条 30 秒估算）")
            st.markdown(f"**{eff['n']} 条 · 工具耗时 {format_seconds(eff['actual_seconds'])}**")
            st.markdown(
                f"人工预估 {format_seconds(eff['manual_seconds'])} · 提效 **{_fmt_multiple(eff['multiple'])}**"
            )
            if eff["mode"] != "llm":
                st.caption("规则降级模式不调用大模型，耗时极短；LLM 模式按真实调用耗时计算。")

    # ---- 环比 + 异常预警 ----
    col_q, col_a = st.columns([1.25, 1.25])
    with col_q:
        if q.get("available"):
            direction = "上升" if q["neg_delta_pp"] > 0 else ("下降" if q["neg_delta_pp"] < 0 else "持平")
            st.markdown(
                f"**环比（后 50% 时段 vs 前 50% 时段）**：负面率 {q['neg_before']}% → {q['neg_after']}%"
                f"（{direction} {abs(q['neg_delta_pp']):.1f}pp）；好评率 {q['good_before']}% → {q['good_after']}%"
                f"（{q['good_delta_pp']:+.1f}pp）　<small>前后各 {q['n_before']} / {q['n_after']} 条</small>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(f"**环比**：未计算 —— {q.get('reason', '样本不足')}")
    with col_a:
        if trend["anomalies"]:
            st.warning("异常预警：" + "；".join(
                f"{a['date']} 负面率 {a['neg_rate']}%（基线 {a['baseline']}%，+{a['rise_pp']}pp，z={a['z']}，n={a['total']}）"
                for a in trend["anomalies"]
            ))
        else:
            st.caption("异常预警：" + str(trend.get("anomaly_note", "未检测到显著异常")))

    # ---- 图表区 2×2 ----
    r1c1, r1c2 = st.columns(2)
    with r1c1:
        st.markdown("##### 情感占比")
        st.plotly_chart(_chart_sentiment(analysis["sentiment"]), width="stretch", config={"displayModeBar": False})
    with r1c2:
        st.markdown(f"##### 主题提及量排行（TOP {analysis['params']['top_n']}）")
        if analysis["themes_top"]:
            st.plotly_chart(_chart_themes(analysis["themes_top"]), width="stretch", config={"displayModeBar": False})
        else:
            st.info("未识别到明确主题。")
    r2c1, r2c2 = st.columns(2)
    with r2c1:
        st.markdown("##### 情感趋势（按日）")
        if trend["available"]:
            st.plotly_chart(_chart_trend(trend), width="stretch", config={"displayModeBar": False})
        else:
            st.info(f"趋势图不可用：{trend.get('reason', '缺少评论时间字段')}")
    with r2c2:
        st.markdown("##### 负面痛点排行（TOP 8）")
        if analysis["pains_top"]:
            st.plotly_chart(_chart_pains(analysis["pains_top"]), width="stretch", config={"displayModeBar": False})
        else:
            st.info("未识别到负面痛点。")

    # ---- 高频观点摘要表 ----
    st.divider()
    st.markdown("##### 高频观点摘要")
    summaries = st.session_state.get("theme_summaries") or {}
    summary_rows = []
    for t in analysis["themes_top"]:
        if t["positive"] >= t["negative"] and t["positive"] > 0:
            dom = "正向"
        elif t["negative"] > 0:
            dom = "负向"
        else:
            dom = "中性"
        s = summaries.get(t["topic"]) or {}
        summary_rows.append(
            {
                "主题": t["topic"],
                "分组": t["group"],
                "情感倾向": dom,
                "核心观点摘要": s.get("summary") or t["summary"],
                "提及次数": t["mentions"],
                "负面数": t["negative"],
            }
        )
    if summary_rows:
        st.dataframe(pd.DataFrame(summary_rows), hide_index=True, width="stretch")
        st.caption(
            "摘要来源：" + ("AI 生成（行动中心已生成主题摘要）" if summaries else "离线模板（基于该主题最高频原文证据片段）")
            + "；在下方选择主题即可下钻原文依据。"
        )
    else:
        st.info("暂无主题摘要。")

    # ---- 主题下钻 ----
    topics = [t["topic"] for t in analysis["themes_top"]]
    if not topics:
        return
    drill_key = f"drill_topic_{analysis['params']['top_n']}"
    if st.session_state.get(drill_key) not in topics:
        st.session_state[drill_key] = topics[0]
    selected_topic = st.selectbox("选择主题查看原文依据", topics, key=drill_key)
    theme = next((t for t in analysis["themes_top"] if t["topic"] == selected_topic), None)
    if theme is None:
        return
    st.caption(
        f"「{theme['topic']}」：提及 {theme['mentions']} 条（正向 {theme['positive']} / 中性 {theme['neutral']} / 负向 {theme['negative']}）"
        f"· 负面提及率 {theme['neg_rate']}% · 优先级分 {theme['priority_score']} · 平均置信度 {theme['avg_confidence']}"
    )

    reviews_by_id = {str(r["review_id"]): r for r in payload.get("reviews", [])}
    aspects_by_review: dict[str, list[dict]] = defaultdict(list)
    for a in payload.get("aspects", []):
        aspects_by_review[str(a["review_id"])].append(a)
    member_ids = sorted(theme.get("mentions_ids", []))
    only_neg = st.checkbox("仅看负面评论", key=f"drill_neg_{selected_topic}")
    show_ids = []
    drill_rows = []
    for rid in member_ids:
        r = reviews_by_id.get(rid)
        if r is None:
            continue
        mine = [a for a in aspects_by_review.get(rid, []) if a["aspect"] == selected_topic]
        if not mine:
            continue
        if only_neg and not any(a["sentiment"] == "negative" for a in mine):
            continue
        show_ids.append(rid)
        drill_rows.append(
            {
                "评论ID": rid,
                "日期": r.get("date", ""),
                "原文": r.get("content", ""),
                "该主题情感": "；".join(sorted({SENT_CN.get(a["sentiment"], "") for a in mine})),
                "紧急度": "；".join(sorted({a.get("urgency", "low") for a in mine})),
                "置信度": r.get("confidence"),
                "证据片段": "；".join(a.get("evidence", "") for a in mine if a.get("evidence", "")),
            }
        )
    if drill_rows:
        st.dataframe(pd.DataFrame(drill_rows), hide_index=True, width="stretch", height=260)
    else:
        st.info("当前筛选下没有评论。")

    if show_ids:
        pick_key = f"drill_review_{selected_topic}"
        if st.session_state.get(pick_key) not in show_ids:
            st.session_state[pick_key] = show_ids[0]
        pick = st.selectbox(
            "查看单条评论证据卡",
            show_ids,
            format_func=lambda rid: f"{rid} · {str(reviews_by_id[rid].get('content', ''))[:26]}",
            key=pick_key,
        )
        r = reviews_by_id[pick]
        mine = [a for a in aspects_by_review.get(pick, []) if a["aspect"] == selected_topic]
        content = str(r.get("content", ""))
        for a in sorted(mine, key=lambda x: -len(str(x.get("evidence", "")))):
            ev = str(a.get("evidence", ""))
            if ev and ev in content:
                content = content.replace(ev, f"**【{ev}】**", 1)
        with st.container(border=True):
            st.markdown(
                f"**{pick}** · {r.get('date') or '无日期'} · AI 整体判定：{SENT_CN.get(r.get('overall_sentiment'), '')}"
                f" · 置信度 {r.get('confidence')}"
            )
            st.markdown(content)
            st.caption(
                f"AI 摘要：{r.get('summary', '')}｜主题证据："
                + " / ".join(
                    f"「{a.get('evidence', '')}」（{SENT_CN.get(a.get('sentiment'), '')}，紧急度 {a.get('urgency', 'low')}，置信度 {a.get('confidence')}）"
                    for a in mine
                )
            )


# ---------------------------------------------------------------------------
# 功能区 2：数据与标签
# ---------------------------------------------------------------------------
def _run_analysis_clicked() -> None:
    """点击「开始分析」：跑真实管线（LLM 或规则降级），显示进度，完成后切回看板。"""
    clean_df = st.session_state.get("clean_df")
    if clean_df is None or len(clean_df) == 0:
        st.error("清洗尚未完成或没有有效评论，请先检查字段映射与数据。")
        return
    scenario_key = st.session_state.scenario_key
    cfg = get_llm_config()

    progress = st.progress(0.0, text="准备分析…")
    status_box = st.empty()

    def cb(done: int, total: int, failed: int, phase: str) -> None:
        progress.progress(min(1.0, done / max(total, 1)), text=f"{phase}：已处理 {done} / 共 {total} 条，失败 {failed} 条")
        status_box.caption(f"当前阶段：{phase}｜已处理 {done} / {total}｜失败跳过 {failed}")

    try:
        client = LLMClient(cfg) if cfg.get("configured") else None
        payload = run_analysis(
            clean_df,
            scenario_key,
            llm_config=cfg,
            client=client,
            storage=_storage(),
            progress_cb=cb,
            params={
                "sentiment_mode": norm_sentiment_mode(st.session_state.sentiment_mode),
                "top_n": int(st.session_state.top_n),
            },
            source=st.session_state.get("source", "demo"),
        )
    except Exception as err:  # noqa: BLE001 - 面向用户的中文提示，堆栈只打到控制台
        traceback.print_exc()
        progress.empty()
        status_box.empty()
        hint = "请检查网络或 LLM_API_KEY 配置后重试" if isinstance(err, LLMError) else "请检查数据或稍后重试"
        st.error(f"分析失败：{str(err)[:160]}（{hint}）")
        return

    meta = payload["meta"]
    st.session_state.result_payload = payload
    st.session_state.result_source = "run"
    _reset_outputs()
    mode_note = "大模型" if meta["mode"] == "llm" else "规则降级"
    progress.progress(1.0, text=f"分析完成：有效 {meta['n_valid']} 条，失败跳过 {meta['n_skipped']} 条，耗时 {meta['duration_s']} 秒")
    st.toast(f"分析完成：有效 {meta['n_valid']} 条，失败跳过 {meta['n_skipped']} 条（{mode_note}模式）")
    _go(NAV_DASH)
    st.rerun()


def _template_csv_bytes() -> bytes:
    """下载用 CSV 模板：5 个标准列 + 3 行占位数据，上传后字段映射可自动匹配（列名即中文别名）。"""
    df = pd.DataFrame(
        [
            {"评论ID": "T001", "评论内容": "整体体验不错，细节很用心，愿意推荐给朋友。", "评论时间": "2026-12-01", "评分": 5, "点赞数": 12},
            {"评论ID": "T002", "评论内容": "外观挺好看的，但个别地方做工一般，中规中矩。", "评论时间": "2026-12-02", "评分": 3, "点赞数": 3},
            {"评论ID": "T003", "评论内容": "体验不太好，问题反馈后也没解决，比较失望。", "评论时间": "2026-12-03", "评分": 1, "点赞数": 0},
        ]
    )
    return df.to_csv(index=False).encode("utf-8-sig")


def render_data_tab() -> None:
    scenario_key = st.session_state.scenario_key
    llm = get_llm_config()

    st.subheader("数据导入")
    st.markdown(
        "**四步完成导入**：① 上传评论 CSV 或加载示例数据 → ② 核对字段映射 → ③ 查看清洗报告 → ④ 点击「开始分析」"
    )
    st.caption("仅必填「评论内容」一列，其余列可留空；支持 UTF-8 / GB18030。内置示例为合成数据，仅用于演示。")

    uploaded = st.file_uploader(
        "上传评论 CSV（把文件拖进下方框内，或点框内 Browse files 选择文件）",
        type=["csv"],
        key=f"uploader_v{st.session_state.get('uploader_version', 0)}",
    )

    tip_col, tpl_col, btn_col, demo_col = st.columns([1.9, 1.05, 1.2, 1.4], vertical_alignment="bottom")
    with tip_col:
        st.caption("没有现成 CSV？下载模板，或直接用示例：")
    with tpl_col:
        st.download_button(
            "下载 CSV 模板",
            data=_template_csv_bytes(),
            file_name="reviewlens_template.csv",
            mime="text/csv",
            width="stretch",
            help="含 5 个标准列（评论ID / 评论内容 / 评论时间 / 评分 / 点赞数）与 3 行示例；填好后在上方上传",
        )
    with btn_col:
        st.button("重新加载示例数据", width="stretch", on_click=_on_reload_demo)
    with demo_col:
        if st.button("加载示例数据并查看看板", width="stretch"):
            _load_demo(scenario_key)
            _go(NAV_DASH)
            st.rerun()

    # 新上传文件：解析并替换当前数据，等待用户确认字段映射
    if uploaded is not None:
        sig = f"{uploaded.name}:{uploaded.size}"
        if st.session_state.get("upload_sig") != sig:
            try:
                df = read_csv_bytes(uploaded.getvalue())
                st.session_state.raw_df = df
                st.session_state.source = "upload"
                st.session_state.upload_sig = sig
                st.session_state.result_payload = None
                st.session_state.result_source = None
                _clear_mapping_keys()
                _reset_outputs()
                st.rerun()
            except CleaningError as err:
                st.error(str(err))

    raw = st.session_state.raw_df
    columns = list(raw.columns)
    options = [NO_COLUMN] + [str(c) for c in columns]

    st.markdown(f"**字段映射**（带 * 为必填；当前数据：{'示例数据' if st.session_state.source == 'demo' else '上传数据'}，共 {len(raw)} 行）")
    guesses = guess_mapping([str(c) for c in columns])
    mapping: dict[str, str | None] = {}
    map_cols = st.columns(len(CANONICAL_FIELDS))
    for i, field in enumerate(CANONICAL_FIELDS):
        fk = field["key"]
        key = f"map_{scenario_key}_{fk}"
        if key not in st.session_state or st.session_state[key] not in options:
            guessed = guesses.get(fk, NO_COLUMN)
            st.session_state[key] = guessed if guessed in options else NO_COLUMN
        label = field["label"] + (" *" if field["required"] else "")
        with map_cols[i]:
            selected = st.selectbox(label, options, key=key)
        mapping[fk] = None if selected == NO_COLUMN else selected

    with st.expander("预览原始数据（前 5 行）", expanded=False):
        st.dataframe(raw.head(5), width="stretch", hide_index=True)

    if mapping.get("content") is None:
        st.warning("请先选择「评论内容」对应的列（必填），才能继续清洗。")
        st.session_state.clean_df = None
        st.session_state.clean_report = None
        return

    try:
        clean_df, report = clean_reviews(raw, mapping)
        st.session_state.clean_df = clean_df
        st.session_state.clean_report = report
    except CleaningError as err:
        st.error(str(err))
        st.session_state.clean_df = None
        st.session_state.clean_report = None
        return

    st.divider()
    st.subheader("清洗报告")
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("原始条数", report["raw_rows"])
    m2.metric("有效条数", report["kept"])
    m3.metric("过滤条数", report["dropped_total"])
    m4.metric("去重删除", report["dropped_duplicate"])
    m5.metric("保留率", f"{report['keep_rate']:.1f}%")
    st.dataframe(pd.DataFrame(report_steps(report)), hide_index=True, width="stretch")

    notes: list[str] = []
    if report["has_date"]:
        notes.append(f"时间范围：{report['date_min']} ~ {report['date_max']}；时间无法解析 {report['bad_dates']} 条")
    else:
        notes.append("未识别到可用的评论时间，后续将隐藏趋势图，环比与异常检测也会跳过")
    if report["bad_ratings"]:
        notes.append(f"评分越界（非 1–5）{report['bad_ratings']} 条，已置空")
    if not report["has_rating"]:
        notes.append("未识别到可用评分（可选字段，不影响分析）")
    st.caption("；".join(notes) + "。")

    with st.expander("清洗后预览（前 20 条，已做 HTML/URL 清理与手机号/邮箱打码）", expanded=False):
        st.dataframe(clean_df.head(20), width="stretch", hide_index=True, height=260)

    st.divider()
    st.subheader("开始分析")
    if llm["configured"]:
        st.caption(
            f"当前数据清洗后 {len(clean_df)} 条；将使用大模型 `{llm['model']}` 逐批抽取（每批 {batch_size()} 条，单条失败自动重试 1 次，仍失败跳过并记录）。"
        )
    else:
        st.caption(
            f"当前数据清洗后 {len(clean_df)} 条；未配置 LLM_API_KEY，将使用规则降级引擎即时完成分析（非大模型结果，页面会明确标注）。"
        )
    run_col, hint_col = st.columns([1, 2.2], vertical_alignment="center")
    with run_col:
        clicked = st.button("开始分析", type="primary", width="stretch")
    with hint_col:
        existing = _get_analysis()
        if existing is not None:
            st.caption(
                f"当前已有结果：{existing['meta'].get('n_valid', 0)} 条有效（{'大模型' if existing['meta'].get('mode') == 'llm' else '规则降级'}模式，"
                f"来源：{'预计算示例' if st.session_state.get('result_source') == 'demo_precomputed' else '本次运行'}）；重新点击将覆盖。"
            )
    if clicked:
        _run_analysis_clicked()

    with st.expander("查看当前场景的标签体系（固定枚举，保证跨期统计口径一致）", expanded=False):
        rows = [
            {
                "分组": t["group"],
                "标签": t["name"],
                "定义": t["definition"],
                "正例": t["positive_example"],
                "反例": t["negative_example"],
            }
            for t in taxonomy_tags(scenario_key)
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.download_button(
            "下载 taxonomy.json",
            data=json.dumps(TAXONOMY["scenarios"][scenario_key], ensure_ascii=False, indent=2).encode("utf-8"),
            file_name=f"taxonomy_{scenario_key}.json",
            mime="application/json",
        )


# ---------------------------------------------------------------------------
# 功能区 3：溯源质检
# ---------------------------------------------------------------------------
def render_quality_tab() -> None:
    analysis = _get_analysis()
    if analysis is None:
        st.info("暂无分析结果。请先到「数据与标签」完成分析。")
        return
    payload = st.session_state.result_payload
    _mode_banner(analysis)

    reviews = payload.get("reviews", [])
    aspects = payload.get("aspects", [])
    aspects_by_review: dict[str, list[dict]] = defaultdict(list)
    for a in aspects:
        aspects_by_review[str(a["review_id"])].append(a)

    # ---- 1) 筛选与评论明细 ----
    st.subheader("结论溯源：按主题 / 情感 / 置信度筛选原评")
    theme_names = [t["topic"] for t in analysis["themes"]]
    f1, f2, f3 = st.columns([1.5, 1, 1], vertical_alignment="bottom")
    with f1:
        topic_filter = st.selectbox("主题筛选", ["全部主题"] + theme_names, key="q_topic")
    with f2:
        senti_filter = st.selectbox("情感倾向", ["全部", "正向", "中性", "负向"], key="q_senti")
    with f3:
        low_only = st.checkbox(f"仅看低置信度（< {LOW_CONFIDENCE_THRESHOLD}）", key="q_low")

    rows = []
    for r in reviews:
        rid = str(r.get("review_id"))
        mine = aspects_by_review.get(rid, [])
        if topic_filter != "全部主题" and not any(a["aspect"] == topic_filter for a in mine):
            continue
        if senti_filter != "全部" and SENT_CN.get(str(r.get("overall_sentiment")), "") != senti_filter:
            continue
        if low_only and float(r.get("confidence", 1.0)) >= LOW_CONFIDENCE_THRESHOLD:
            continue
        rows.append(
            {
                "评论ID": rid,
                "日期": r.get("date", ""),
                "原文": r.get("content", ""),
                "主题": "；".join(a["aspect"] for a in mine) or "（无明确主题）",
                "AI情感": SENT_CN.get(str(r.get("overall_sentiment")), ""),
                "置信度": r.get("confidence"),
                "证据片段": "；".join(a["evidence"] for a in mine if a.get("evidence")),
            }
        )
    st.caption(f"筛选结果：{len(rows)} / {len(reviews)} 条评论；每行的主题与证据片段均可回到原文定位。")
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=300)
    else:
        st.info("没有符合条件的评论，请放宽筛选条件。")

    # ---- 2) 质量校验 ----
    st.divider()
    st.subheader("质量校验")
    golden = _get_golden_eval(analysis, payload)
    q = analysis["quality"]
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("评测集抽检条数", f"{golden['n']} 条" if golden.get("available") else "—")
    m2.metric("情感一致率", f"{golden['sentiment_agreement']}%" if golden.get("available") else "—")
    m3.metric("主题完全一致率", f"{golden['aspect_exact_agreement']}%" if golden.get("available") else "—")
    m4.metric("低置信度占比", f"{q['low_conf_rate']}%", help=f"整体置信度 < {LOW_CONFIDENCE_THRESHOLD} 的有效评论占比；规则降级模式置信度上限为 0.5")
    m5.metric("失败跳过 / 失败率", f"{q['n_skipped']} 条 / {q['skip_rate']}%")

    if golden.get("available"):
        hit = golden.get("aspect_hit_rate")
        st.caption(
            f"口径：情感一致率 = AI 整体情感与人工标注一致的条数 / 已标注条数（{golden['sentiment_match']}/{golden['n']}）；"
            f"主题完全一致率 = AI 主题集合与人工主题集合完全相同的条数 / 已标注条数；"
            f"主题命中率 = 人工主题被 AI 覆盖的比例（{hit if hit is not None else '—'}%）；"
            f"评测集为影视短评示例数据的 {golden['n']} 条人工标注，另有 {golden.get('missing', 0)} 条未匹配未计入。"
        )
        with st.expander("混淆矩阵（行 = 人工标注，列 = AI 判定）", expanded=False):
            st.dataframe(
                confusion_dataframe(golden["confusion"], golden["labels_cn"]),
                hide_index=True,
                width="stretch",
            )
        with st.expander(f"抽检对比样例（不一致 {golden['n'] - golden['sentiment_match']} 条情感 / {golden['n'] - golden['aspect_exact_match']} 条主题）", expanded=False):
            cmp_rows = [
                {
                    "评论ID": r["review_id"],
                    "原文": r["content"],
                    "人工情感": r["human_sentiment_cn"],
                    "AI情感": r["ai_sentiment_cn"],
                    "情感一致": "是" if r["sentiment_match"] else "否",
                    "人工主题": r["human_aspects_text"] or "（无）",
                    "AI主题": r["ai_aspects_text"] or "（无）",
                    "主题一致": "是" if r["aspect_match"] else "否",
                }
                for r in golden["rows"]
            ]
            st.dataframe(pd.DataFrame(cmp_rows), hide_index=True, width="stretch", height=320)
    else:
        st.info(
            f"{golden.get('reason', '当前场景暂无内置评测集')}。内置 60 条人工评测集对应影视短评示例数据；"
            "其他场景可使用下方「现场抽标」实时验证一致率。"
        )

    # ---- 3) 现场抽标 ----
    st.markdown("##### 现场抽标（随机 20 条，实时计算一致率）")
    run_sig = f"{analysis['meta'].get('run_id')}:{analysis['kpis']['n_valid']}"
    if st.button("换一组抽样", key="btn_resample"):
        st.session_state.live_seed = int(st.session_state.get("live_seed", 42)) + 1
        st.session_state.live_sample_sig = None
        st.session_state.live_editor_version = int(st.session_state.get("live_editor_version", 0)) + 1
        st.session_state.pop("live_eval_result", None)
        st.rerun()

    if st.session_state.get("live_sample_sig") != run_sig:
        seed = int(st.session_state.get("live_seed", 42))
        rng = random.Random(seed)
        ids = [str(r.get("review_id")) for r in reviews]
        st.session_state.live_sample_ids = rng.sample(ids, min(20, len(ids)))
        st.session_state.live_sample_sig = run_sig
        st.session_state.live_editor_version = int(st.session_state.get("live_editor_version", 0)) + 1
        st.session_state.pop("live_eval_result", None)

    reviews_by_id = {str(r.get("review_id")): r for r in reviews}
    sample_ids = [rid for rid in st.session_state.get("live_sample_ids", []) if rid in reviews_by_id]
    base_rows = []
    for rid in sample_ids:
        r = reviews_by_id[rid]
        base_rows.append(
            {
                "评论ID": rid,
                "原文": r.get("content", ""),
                "AI情感": SENT_CN.get(str(r.get("overall_sentiment")), ""),
                "AI主题": "；".join(a["aspect"] for a in aspects_by_review.get(rid, [])),
                "人工情感": "",
                "人工主题": "",
            }
        )
    base_df = pd.DataFrame(base_rows)
    editor_key = f"live_editor_v{st.session_state.get('live_editor_version', 0)}"
    try:
        edited = st.data_editor(
            base_df,
            key=editor_key,
            hide_index=True,
            width="stretch",
            height=420,
            disabled=["评论ID", "原文", "AI情感", "AI主题"],
            column_config={
                "评论ID": st.column_config.TextColumn("评论ID", width="small"),
                "原文": st.column_config.TextColumn("原文", width="large"),
                "AI情感": st.column_config.TextColumn("AI情感", width="small"),
                "AI主题": st.column_config.TextColumn("AI主题", width="medium"),
                "人工情感": st.column_config.SelectboxColumn("人工情感（请选择）", options=["正向", "中性", "负向"], required=False),
                "人工主题": st.column_config.TextColumn("人工主题（分号分隔，可留空）", help="按你的判断填写主题，多个用 ; 分隔"),
            },
        )
    except Exception as err:  # 兼容旧版本 Streamlit 的降级提示
        st.warning(f"现场抽标表格暂不可用：{str(err)[:80]}")
        edited = base_df

    sample_rows = []
    for _, row in edited.iterrows():
        human_cn = str(row.get("人工情感") or "").strip()
        sample_rows.append(
            {
                "review_id": str(row["评论ID"]),
                "ai_sentiment": CN_TO_KEY.get(str(row["AI情感"]).strip(), ""),
                "ai_aspects": split_aspects(row.get("AI主题")),
                "human_sentiment": CN_TO_KEY.get(human_cn),
                "human_aspects": split_aspects(row.get("人工主题")),
            }
        )
    live = evaluate_live(sample_rows)
    st.session_state.live_eval_result = live if live["labeled"] > 0 else None
    if live["labeled"] > 0:
        hit = live.get("aspect_hit_rate")
        st.markdown(
            f"已标注 **{live['labeled']} / {live['total']}** 条：情感一致率 **{live['sentiment_agreement']}%**"
            f"（{live['sentiment_match']}/{live['n']}）｜主题完全一致率 **{live['aspect_exact_agreement']}%**｜"
            f"主题命中率 **{hit if hit is not None else '—'}%**"
        )
        if live["sentiment_mismatches"]:
            with st.expander(f"情感不一致的 {len(live['sentiment_mismatches'])} 条", expanded=False):
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "评论ID": r["review_id"],
                                "人工标注": SENT_CN.get(r["human_sentiment"], ""),
                                "AI 判定": SENT_CN.get(r["ai_sentiment"], ""),
                            }
                            for r in live["sentiment_mismatches"]
                        ]
                    ),
                    hide_index=True,
                    width="stretch",
                )
    else:
        st.caption("在表格「人工情感」列选择你的判断即可实时计算一致率；未填写的条目不进入分母，主题留空按「无明确主题」参与比较。")

    # ---- 4) 导出 ----
    st.divider()
    st.subheader("导出分析结果")
    e1, e2, e3 = st.columns([1, 1, 1])
    with e1:
        st.download_button(
            "下载评论级 CSV",
            data=reviews_csv_bytes(payload),
            file_name=f"reviews_{analysis['meta'].get('run_id', 'result')}.csv",
            mime="text/csv",
            width="stretch",
        )
    with e2:
        st.download_button(
            "下载方面级 CSV",
            data=aspects_csv_bytes(payload),
            file_name=f"aspects_{analysis['meta'].get('run_id', 'result')}.csv",
            mime="text/csv",
            width="stretch",
        )
    with e3:
        failed_df = failed_dataframe(payload)
        st.download_button(
            "下载失败跳过记录 CSV",
            data=failed_df.to_csv(index=False).encode("utf-8-sig") if not failed_df.empty else "评论ID,失败原因\n".encode("utf-8-sig"),
            file_name=f"failed_{analysis['meta'].get('run_id', 'result')}.csv",
            mime="text/csv",
            width="stretch",
            disabled=failed_df.empty,
        )
    st.caption("CSV 统一使用 UTF-8-SIG 编码，Excel 直接打开不乱码。")


# ---------------------------------------------------------------------------
# 功能区 4：AI 行动中心
# ---------------------------------------------------------------------------
def _llm_client_or_none() -> LLMClient | None:
    cfg = get_llm_config()
    if not cfg.get("configured"):
        return None
    try:
        return LLMClient(cfg)
    except Exception:
        return None


def render_actions_tab() -> None:
    analysis = _get_analysis()
    if analysis is None:
        st.info("暂无分析结果。请先到「数据与标签」完成分析。")
        return
    payload = st.session_state.result_payload
    _mode_banner(analysis)
    llm = get_llm_config()
    st.caption(
        "当前生成方式："
        + (
            f"大模型 `{llm['model']}`（生成后做数字核验，不通过自动重试并回退规则模板）"
            if llm["configured"]
            else "规则模板（未配置 LLM_API_KEY）；所有数字来自本次统计"
        )
    )
    run_id = str(analysis["meta"].get("run_id", "demo"))

    # ---- 1) 口碑周报 ----
    st.subheader("1. 口碑周报")
    wc1, wc2 = st.columns([1, 3], vertical_alignment="center")
    with wc1:
        gen_weekly = st.button("一键生成口碑周报", type="primary", width="stretch", key="btn_weekly")
    with wc2:
        st.caption("结构固定：整体口碑概况 / TOP3 好评点 / TOP3 核心痛点 / 本周优化建议；只喂统计与代表原文，禁止编造数字与评论。")
    if gen_weekly:
        with st.spinner("正在生成周报…"):
            try:
                st.session_state.weekly_report = generate_weekly_report(analysis, payload, _llm_client_or_none())
            except Exception as err:  # noqa: BLE001
                st.error(f"周报生成失败：{str(err)[:120]}")
    wr = st.session_state.get("weekly_report")
    if wr:
        src_label = {
            "llm": f"大模型生成（{wr.get('model', '-')}）",
            "rule": "规则模板生成（未配置 LLM Key）",
            "rule_fallback": "规则模板生成（LLM 输出未通过校验）",
        }.get(wr.get("source", "rule"), "规则模板生成")
        if wr.get("warning"):
            st.warning(wr["warning"])
        with st.container(border=True):
            st.markdown(wr["text"])
        st.caption(f"生成方式：{src_label}｜Prompt 版本：{wr.get('prompt_version', PROMPT_VERSION)}｜下方代码块右上角可一键复制")
        with st.expander("复制 Markdown 源码", expanded=False):
            st.code(wr["text"], language="markdown")

    # ---- 2) 改进任务清单 ----
    st.divider()
    st.subheader("2. 改进任务清单")
    tasks = _get_tasks(analysis, payload)
    if not tasks:
        st.info("未识别到负面痛点，无需生成改进任务。")
    else:
        task_df = pd.DataFrame(
            [
                {
                    "优先级": t["priority"],
                    "问题主题": t["topic"],
                    "负面提及数": t["negative"],
                    "负面提及率(%)": t["neg_rate"],
                    "优先级分": t["priority_score"],
                    "建议动作": t["action"],
                    "状态": t["status_cn"],
                    "原文依据": "；".join(f"{x['comment_id']}『{x['quote']}』" for x in t["evidence_detail"]),
                }
                for t in tasks
            ]
        )
        edited_tasks = st.data_editor(
            task_df,
            key=f"task_editor_{run_id}",
            hide_index=True,
            width="stretch",
            disabled=["优先级", "问题主题", "负面提及数", "负面提及率(%)", "优先级分", "建议动作", "原文依据"],
            column_config={
                "状态": st.column_config.SelectboxColumn("状态", options=["待处理", "进行中", "已完成"], required=True),
                "建议动作": st.column_config.TextColumn("建议动作", width="large"),
                "原文依据": st.column_config.TextColumn("原文依据", width="large"),
            },
        )
        changed = False
        for i, t in enumerate(tasks):
            if i >= len(edited_tasks):
                break
            new_cn = str(edited_tasks.iloc[i].get("状态") or "").strip()
            if new_cn != t["status_cn"] and new_cn in CN_TO_STATUS:
                _storage().set_task(run_id, t["topic"], CN_TO_STATUS[new_cn])
                changed = True
        if changed:
            st.toast("任务状态已保存")
        st.caption(
            "排序依据：priority_score = 负面最高紧急度权重（高 100 / 中 50 / 低 10）+ min(负面条数, 10) × 4 + 负面提及率 × 20；"
            "P0 ≥ 110，P1 ≥ 70，其余 P2。状态列可直接修改并即时保存。"
        )
        with st.expander("查看每条任务的原文依据", expanded=False):
            for t in tasks:
                st.markdown(f"**{t['priority']} · {t['topic']}**（负面 {t['negative']} 条，负面提及率 {t['neg_rate']}%，优先级分 {t['priority_score']}）")
                for x in t["evidence_detail"]:
                    st.markdown(f"- `{x['comment_id']}`『{x['quote']}』（紧急度 {x['urgency']}）")
        st.download_button(
            "导出任务清单 CSV",
            data=tasks_csv_bytes(tasks),
            file_name=f"tasks_{run_id}.csv",
            mime="text/csv",
        )

    # ---- 3) 痛点内容生成 ----
    st.divider()
    st.subheader("3. 痛点内容生成")
    pains = [t["topic"] for t in analysis["pains"]]
    if not pains:
        st.info("当前没有负面痛点主题，暂无可生成的应对内容。")
    else:
        topic = st.selectbox("选择痛点主题", pains, key="action_topic")
        theme = next((t for t in analysis["themes"] if t["topic"] == topic), None)
        if theme:
            st.caption(
                f"「{topic}」：负面 {theme['negative']} 条 / 提及 {theme['mentions']} 条（负面提及率 {theme['neg_rate']}%）"
                f"· 优先级分 {theme['priority_score']}；生成内容只基于该主题的统计与负面原文。"
            )
        bcols = st.columns(3)
        for col, (atype, label) in zip(bcols, ACTION_TYPES.items()):
            with col:
                if st.button(f"生成{label}", key=f"btn_action_{atype}", width="stretch"):
                    with st.spinner(f"正在生成{label}…"):
                        try:
                            res = generate_action_text(atype, topic, analysis, payload, _llm_client_or_none())
                        except Exception as err:  # noqa: BLE001
                            res = {
                                "text": f"生成失败：{str(err)[:120]}",
                                "source": "error",
                                "model": "-",
                                "citations": [],
                                "warning": "",
                                "action_type": atype,
                                "label": label,
                            }
                    results = st.session_state.get("action_results") or {}
                    results[(topic, atype)] = res
                    st.session_state.action_results = results

        results = st.session_state.get("action_results") or {}
        shown = [(atype, results[(topic, atype)]) for atype in ACTION_TYPES if (topic, atype) in results]
        if shown:
            for atype, res in shown:
                src = "大模型生成" if res.get("source") == "llm" else "规则模板生成"
                st.markdown(f"**{res.get('label', ACTION_TYPES[atype])}** · {topic}　<small>（{src}）</small>", unsafe_allow_html=True)
                if res.get("warning"):
                    st.warning(res["warning"])
                with st.container(border=True):
                    if res.get("source") == "error":
                        st.error(res.get("text", "生成失败"))
                    else:
                        st.markdown(res.get("text", ""))
                if res.get("citations"):
                    st.caption("引用评论：" + "、".join(res["citations"]))
                with st.expander(f"复制源码 · {ACTION_TYPES[atype]}", expanded=False):
                    st.code(res.get("text", ""), language="text")
        else:
            st.caption("点击上方任一按钮生成对应文案；结果会保留在当前分析下，可分别展开源码一键复制。")

    # ---- 4) 完整报告导出 ----
    st.divider()
    st.subheader("4. 完整报告导出")
    report = _build_report(analysis, payload)
    rc1, rc2 = st.columns([1, 2.4], vertical_alignment="center")
    with rc1:
        st.download_button(
            "下载完整 Markdown 报告",
            data=markdown_bytes(report),
            file_name=f"reviewlens_report_{st.session_state.scenario_key}.md",
            mime="text/markdown",
            type="primary",
            width="stretch",
        )
    with rc2:
        extras = []
        if st.session_state.get("weekly_report"):
            extras.append("周报")
        if st.session_state.get("action_results"):
            extras.append(f"痛点文案 {len(st.session_state.action_results)} 条")
        st.caption(
            f"合并：看板核心结论 + 情感分布 + 主题/痛点排行 + 任务清单（{len(tasks)} 项）"
            + ("+" + "、".join(extras) if extras else "（尚未生成周报/话术，可先生成再下载）")
            + f" + 质检结果 + 数据附录；当前约 {len(report)} 字符。"
        )
    with st.expander("预览报告（Markdown 渲染）", expanded=False):
        st.markdown(report)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
render_sidebar()
_current_analysis = _get_analysis()
_current_payload = st.session_state.get("result_payload")
render_header(_current_analysis, _current_payload)
page = render_nav()

if page == NAV_DASH:
    render_dashboard()
elif page == NAV_DATA:
    render_data_tab()
elif page == NAV_QUALITY:
    render_quality_tab()
else:
    render_actions_tab()
