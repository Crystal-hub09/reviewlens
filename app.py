"""ReviewLens · 口碑透镜 — Streamlit 入口。

主区 4 个功能区（横向单选导航，便于分析完成后自动切回看板）：
  1. 核心看板（默认）：KPI + 环比/异常预警 + 四图 + 高频观点摘要 + 主题下钻原文
  2. 数据导入：单屏工作台（拖放上传 / 粘贴 / 示例数据、回执、自动字段映射与清洗摘要、吸底开始分析）
  3. 溯源质检：筛选原评、人工一致率与混淆矩阵、现场抽标 20 条、CSV 导出
  4. AI 行动中心：口碑周报、优先级任务清单、痛点话术/需求/安抚文案、完整 Markdown 报告

约定：UI 层不写业务计算，全部调用 cleaning / pipeline / analytics / evaluation / insights / export。
"""

from __future__ import annotations

import hashlib
import importlib
import json
import random
import sys
import traceback
from collections import defaultdict
from datetime import date, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

# ---------------------------------------------------------------------------
# 本地模块缓存自愈：Streamlit Community Cloud 的常驻进程在代码更新后，可能仍保留
# 旧版本的本地模块（如旧 analytics.py 缺少新导出的常量/函数，触发 ImportError）。
# 启动时用构建标记比对（与 config.BUILD_TAG 保持一致）：标记不一致则清理本地模块缓存，
# 让本次运行从最新源码重新导入；正常本地运行或模块已是最新时不会重复清理。
# ---------------------------------------------------------------------------
_BUILD_TAG = "1.3.8"
_LOCAL_MODULES = (
    "analytics",
    "calibration",
    "cleaning",
    "config",
    "decision",
    "evaluation",
    "export",
    "insights",
    "llm_client",
    "pipeline",
    "prompts",
    "schema",
    "fallback",
    "storage",
    "ui",
)
if getattr(sys.modules.get("config"), "BUILD_TAG", None) != _BUILD_TAG:
    for _mod_name in _LOCAL_MODULES:
        sys.modules.pop(_mod_name, None)
    importlib.invalidate_caches()

import ui

from analytics import (
    ALL_TOPICS,
    LOW_CONFIDENCE_THRESHOLD,
    SENTI_ALL,
    SENTI_LABEL_TO_KEYS,
    analyze,
    compare_periods,
    default_compare_ranges,
    filter_payload,
    format_seconds,
    keyword_tokens,
    load_demo_result,
    norm_sentiment_mode,
    normalize_date_range,
    overall_negative_rate,
    payload_date_bounds,
)
from calibration import apply_calibrations, calibration_jsonl, calibration_samples
from decision import (
    build_rule_insight_brief,
    prioritize_pains,
    takeaway_pains,
    takeaway_sentiment,
    takeaway_themes,
    takeaway_trend,
    topic_drawer_detail,
)
from cleaning import (
    NO_COLUMN,
    CleaningError,
    clean_reviews,
    guess_mapping,
    load_demo_reviews,
    read_csv_bytes,
    read_excel_bytes,
    report_steps,
    text_to_dataframe,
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
    excel_bytes,
    failed_dataframe,
    markdown_bytes,
    reviews_csv_bytes,
    reviews_dataframe,
    tasks_csv_bytes,
)
from insights import (
    CN_TO_STATUS,
    STATUS_CN,
    AsyncBriefRunner,
    generate_action_text,
    generate_insight_brief,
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

ui.inject_styles()
ui.bind_parent_behaviors(scroll_top=bool(st.session_state.pop("_scroll_top_pending", False)))

SCENARIO_CFG = load_scenario_config()
SCENARIOS: dict = SCENARIO_CFG["scenarios"]
DEFAULT_SCENARIO: str = SCENARIO_CFG["default_scenario"]
CANONICAL_FIELDS: list[dict] = SCENARIO_CFG["canonical_fields"]
DEMO_FIELD_MAPPING: dict = SCENARIO_CFG["demo_field_mapping"]
TAXONOMY = load_taxonomy()

SENTIMENT_THREE = "三分类（正向 / 中性 / 负向）"
SENTIMENT_TWO = "二分类（好评 / 差评）"
NAV_DASH, NAV_DATA, NAV_QUALITY, NAV_ACTIONS = "核心看板", "数据导入", "溯源质检", "AI 行动中心"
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
    "_scoped_analysis",
    "_calibrated_payload",
    "_dash_export_cache",
    "_analysis_notice",
]

DRILL_PAGE_SIZE = 6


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
    st.session_state.pop("upload_meta", None)
    st.session_state["paste_open"] = False
    st.session_state.pop("_upload_error", None)
    st.session_state.pop("_paste_error", None)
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
    _reset_dash_filters()
    _reset_outputs()


def _reset_dash_filters() -> None:
    """切换数据 / 重跑分析时清空看板全局筛选（含关键词 / 时间 / 周期对比）与下钻页签状态。"""
    st.session_state["dash_sentiment"] = SENTI_ALL
    st.session_state["dash_topic"] = ALL_TOPICS
    st.session_state["dash_keyword"] = ""
    for key in list(st.session_state.keys()):
        skey = str(key)
        if skey.startswith(("drill_tabs", "drill_page_", "_dash_pending_")):
            st.session_state.pop(key, None)
    for key in ("dash_date_range", "cmp_cur", "cmp_base", "_calib_sig", "drawer_topic", "_insight_brief_cache"):
        st.session_state.pop(key, None)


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
    st.session_state.dash_sentiment = SENTI_ALL
    st.session_state.dash_topic = ALL_TOPICS
    st.session_state.dash_keyword = ""
    _load_demo(DEFAULT_SCENARIO)


_init_state()


def _effective_payload() -> dict | None:
    """把人工校准叠加到当前结果上（按 run_id 读取 SQLite；无校准时直接返回原始 payload）。"""
    base = st.session_state.get("result_payload")
    if not base:
        return None
    run_id = str(base.get("meta", {}).get("run_id", ""))
    calibrations = _storage().get_calibrations(run_id)
    if not calibrations:
        st.session_state["_calib_sig"] = ""
        return base
    raw = json.dumps(calibrations, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    sig = hashlib.sha1(raw).hexdigest()[:10]
    st.session_state["_calib_sig"] = sig
    cache_key = f"{run_id}:{sig}"
    cache = st.session_state.get("_calibrated_payload")
    if isinstance(cache, dict) and cache.get("key") == cache_key:
        return cache["payload"]
    effective = apply_calibrations(base, calibrations)
    st.session_state["_calibrated_payload"] = {"key": cache_key, "payload": effective}
    return effective


def _get_analysis() -> dict | None:
    """从当前 payload（叠加人工校准）计算看板指标（带会话内缓存，参数 / 校准变化自动重算）。"""
    payload = _effective_payload()
    if not payload:
        return None
    mode = norm_sentiment_mode(st.session_state.sentiment_mode)
    top_n = int(st.session_state.top_n)
    key = (payload.get("meta", {}).get("run_id"), mode, top_n, st.session_state.get("_calib_sig", ""))
    if st.session_state.get("_analysis_key") != key or "_analysis" not in st.session_state:
        st.session_state._analysis = analyze(payload, sentiment_mode=mode, top_n=top_n)
        st.session_state["_analysis_key"] = key
    return st.session_state._analysis


# ---------------------------------------------------------------------------
# 看板全局筛选：情感 / 主题 / 时间范围 / 关键词
# （只联动统计展示，不重跑大模型、不写缓存）
# ---------------------------------------------------------------------------
def _sentiment_filter_options(mode: str) -> list[str]:
    return ["全部", "好评", "差评"] if mode == "two" else ["全部", "正向", "中性", "负向"]


def _filter_payload(
    payload: dict,
    sentiment_label: str | None = None,
    topic: str | None = None,
    *,
    date_range: tuple[str, str] | None = None,
    keyword: str | None = None,
) -> dict:
    """兼容旧调用位置的薄封装，实际逻辑在 analytics.filter_payload。"""
    return filter_payload(
        payload,
        sentiment_label=sentiment_label,
        topic=topic,
        date_range=date_range,
        keyword=keyword,
    )


def _get_scoped_analysis(
    analysis: dict,
    payload: dict,
    sentiment_label: str,
    date_range: tuple[str, str] | None,
    keyword: str | None,
    mode: str,
    top_n: int,
) -> dict:
    """当前情感 / 时间 / 关键词筛选范围内的重新聚合（主题排行 / 痛点 / 摘要）。"""
    bounds = normalize_date_range(date_range)
    tokens = keyword_tokens(keyword)
    if sentiment_label in ("全部", "", None) and not bounds and not tokens:
        return analysis
    key = (
        f"{analysis['meta'].get('run_id')}:{analysis['meta'].get('scenario')}:"
        f"{analysis['kpis']['n_valid']}:{sentiment_label}:{bounds}:{tokens}:{mode}:{top_n}:"
        f"{st.session_state.get('_calib_sig', '')}"
    )
    cache = st.session_state.get("_scoped_analysis")
    if isinstance(cache, dict) and cache.get("key") == key:
        return cache["value"]
    scoped_payload = filter_payload(
        payload, sentiment_label=sentiment_label, date_range=bounds, keyword=keyword
    )
    value = analyze(scoped_payload, sentiment_mode=mode, top_n=top_n)
    st.session_state["_scoped_analysis"] = {"key": key, "value": value}
    return value


def _clear_dash_sentiment() -> None:
    st.session_state["dash_sentiment"] = SENTI_ALL


def _clear_dash_topic() -> None:
    st.session_state["dash_topic"] = ALL_TOPICS
    st.session_state.pop("drawer_topic", None)


def _clear_dash_keyword() -> None:
    st.session_state["dash_keyword"] = ""


def _clear_dash_date() -> None:
    bounds = st.session_state.get("_date_bounds")
    if bounds:
        st.session_state["dash_date_range"] = bounds


def _clear_dash_filters() -> None:
    st.session_state["dash_sentiment"] = SENTI_ALL
    st.session_state["dash_topic"] = ALL_TOPICS
    st.session_state["dash_keyword"] = ""
    st.session_state.pop("drawer_topic", None)
    bounds = st.session_state.get("_date_bounds")
    if bounds:
        st.session_state["dash_date_range"] = bounds


def _toggle_pie_sentiment(label: str) -> None:
    st.session_state["dash_sentiment"] = SENTI_ALL if st.session_state.get("dash_sentiment") == label else label


def _on_topic_select() -> None:
    topic = st.session_state.get("dash_topic")
    if topic and topic != ALL_TOPICS:
        # 切主题筛选时同步打开下方对应的主题页签（在页签控件创建前写入状态）
        st.session_state["drill_tabs"] = topic
        # 同时打开右侧主题洞察抽屉（再次选择「全部主题」时由清除逻辑收起）
        st.session_state["drawer_topic"] = topic
    else:
        st.session_state.pop("drawer_topic", None)


def _close_drawer() -> None:
    st.session_state.pop("drawer_topic", None)


def _set_page(page_key: str, page: int) -> None:
    st.session_state[page_key] = page


def _on_only_neg_change(topic: str) -> None:
    st.session_state[f"drill_page_{topic}"] = 1


def _get_tasks(analysis: dict, payload: dict) -> list[dict]:
    run_id = str(analysis["meta"].get("run_id", "demo"))
    return make_tasks(analysis, payload, _storage().get_tasks(run_id))


def _get_golden_eval(analysis: dict, payload: dict) -> dict:
    # 评测衡量的是 AI 原始抽取质量，因此始终用未叠加人工校准的原始 payload
    base = st.session_state.get("result_payload") or payload
    key = f"{analysis['meta'].get('run_id')}:{analysis['kpis']['n_valid']}"
    cache = st.session_state.get("golden_eval")
    if isinstance(cache, dict) and cache.get("key") == key:
        return cache["value"]
    value = evaluate(base, load_golden(st.session_state.scenario_key))
    st.session_state.golden_eval = {"key": key, "value": value}
    return value


def _compare_ranges(payload: dict) -> tuple[tuple[date, date], tuple[date, date]] | None:
    """当前期 / 基准期日期（优先取看板控件状态，缺失时用默认最近 7 天 vs 前 7 天）。"""
    defaults = default_compare_ranges(payload)
    if not defaults:
        return None
    bounds = payload_date_bounds(payload)

    def pick(key: str, fallback: tuple[str, str]) -> tuple[date, date]:
        val = st.session_state.get(key)
        if isinstance(val, (tuple, list)) and len(val) >= 1 and isinstance(val[0], date):
            s = val[0]
            e = val[1] if len(val) > 1 and isinstance(val[1], date) else val[0]
            if s > e:
                s, e = e, s
            if not bounds or (bounds[0] <= s and e <= bounds[1]):
                return s, e
        return date.fromisoformat(fallback[0]), date.fromisoformat(fallback[1])

    return pick("cmp_base", defaults["base"]), pick("cmp_cur", defaults["current"])


def _current_compare(payload: dict | None, mode: str) -> dict | None:
    if not payload:
        return None
    ranges = _compare_ranges(payload)
    if not ranges:
        return None
    return compare_periods(payload, ranges[0], ranges[1], mode)


@st.cache_resource
def _brief_runner() -> AsyncBriefRunner:
    """跨 rerun / 会话共享的后台洞察摘要任务表（大模型生成不阻塞页面首屏）。"""
    return AsyncBriefRunner()


def _get_insight_brief(
    analysis: dict,
    payload: dict,
    *,
    comparison: dict | None,
    scope_label: str,
    cache_sig: str,
) -> dict:
    """L1 顶部洞察摘要：规则版立即返回；有 Key 时后台线程生成大模型版，完成后自动替换。

    返回 dict 中若带 `_pending=True`，表示大模型版正在后台生成，前端需挂轮询片段自动替换。
    """
    key = (
        f"{_BUILD_TAG}:{analysis['meta'].get('run_id')}:{analysis['meta'].get('scenario')}:"
        f"{analysis['kpis'].get('n_valid')}:{scope_label}:{cache_sig}:"
        f"{st.session_state.get('_calib_sig', '')}"
    )
    cache = st.session_state.get("_insight_brief_cache")
    if isinstance(cache, dict) and cache.get("key") == key:
        return cache["value"]

    scenario_key = str(analysis["meta"].get("scenario", "movie"))
    rule_value = build_rule_insight_brief(
        analysis, payload, scenario_key, comparison=comparison, scope_label=scope_label
    )
    cfg = get_llm_config()
    if not cfg.get("configured"):
        value = {**rule_value, "source": "rule", "model": "rule-template", "warning": ""}
        st.session_state["_insight_brief_cache"] = {"key": key, "value": value}
        return value

    runner = _brief_runner()
    status, done_value, error = runner.poll(key)
    if status == "done":
        if isinstance(done_value, dict):
            value = done_value
        else:
            reason = (error or "后台任务未返回结果")[:80]
            value = {
                **rule_value,
                "source": "rule_fallback",
                "model": "rule-template",
                "warning": f"大模型摘要生成失败（{reason}），已回退为规则洞察。",
            }
        st.session_state["_insight_brief_cache"] = {"key": key, "value": value}
        return value
    if status == "missing":
        llm_client = _llm_client_or_none()
        if llm_client is None:
            value = {**rule_value, "source": "rule", "model": "rule-template", "warning": ""}
            st.session_state["_insight_brief_cache"] = {"key": key, "value": value}
            return value
        started = runner.start(
            key,
            lambda: generate_insight_brief(
                analysis, payload, llm_client, comparison=comparison, scope_label=scope_label
            ),
        )
        if not started:
            # 并发已满且未能入队：本次先展示规则版（不标记 pending，避免轮询空转）
            return {**rule_value, "source": "rule", "model": "rule-template", "warning": ""}
    return {**rule_value, "source": "rule", "model": "rule-template", "warning": "", "_pending": True}


@st.fragment(run_every=1.2)
def _insight_brief_pending_fragment(
    analysis: dict,
    payload: dict,
    *,
    comparison: dict | None,
    scope_label: str,
    cache_sig: str,
) -> None:
    """大模型洞察摘要生成期间：先展示规则版并每 1.2 秒轮询，完成后整页刷新替换。"""
    brief = _get_insight_brief(
        analysis, payload, comparison=comparison, scope_label=scope_label, cache_sig=cache_sig
    )
    if brief.get("_pending"):
        st.markdown(ui.insight_brief_html(brief), unsafe_allow_html=True)
        return
    st.rerun(scope="app")


def _build_report(analysis: dict | None, payload: dict | None) -> str:
    if analysis is None or payload is None:
        return ""
    mode = norm_sentiment_mode(st.session_state.get("sentiment_mode", "three"))
    return build_markdown_report(
        analysis=analysis,
        payload=payload,
        weekly_report=st.session_state.get("weekly_report"),
        tasks=_get_tasks(analysis, payload),
        action_results=st.session_state.get("action_results"),
        golden_eval=_get_golden_eval(analysis, payload),
        live_eval=st.session_state.get("live_eval_result"),
        period_compare=_current_compare(payload, mode),
    )


def _mode_banner(analysis: dict) -> None:
    """数据来源身份 + 运行模式分层标注（v1.3.3）。

    - 示例数据：用 info 蓝状态条明确「不是你的评论」，给「导入我的数据」动作，
      规则降级说明降为次级；配置了 Key（LLM 模式）时仍保留身份提示，只把次级说明改成大模型。
    - 用户数据（上传 / 粘贴）：只在规则降级时提示非大模型结果。
    - 大模型全部失败切规则：保留红色 error 强提示。
    关闭仅对当前「场景 + 运行 + 参数」组合生效，切换配置后复现。
    """
    meta = analysis["meta"]
    if meta.get("fallback_from") == "llm":
        st.error(
            f"大模型调用全部失败（{meta.get('llm_failure_count', analysis['kpis']['n_skipped'])} 条均未成功），"
            "已自动切换为规则降级模式并展示规则结果；请检查 LLM_API_KEY / 网络 / 模型名后重新分析。"
        )
        return

    is_demo = st.session_state.get("result_source") == "demo_precomputed"
    is_llm = meta.get("mode") == "llm"
    # 用户数据 + 大模型模式：无需任何提示
    if not is_demo and is_llm:
        return

    # 关闭仅对当前「场景 + 运行 + 参数」组合生效；切换配置 / 重新分析会复现
    banner_key = (
        f"{meta.get('run_id')}:{meta.get('scenario')}:{st.session_state.get('result_source')}:"
        f"{st.session_state.get('sentiment_mode')}:{st.session_state.get('top_n')}"
    )
    if st.session_state.get("_banner_dismissed_key") == banner_key:
        return

    if is_demo:
        scenario_key = str(st.session_state.get("scenario_key", "demo"))
        scenario_name = SCENARIOS.get(scenario_key, {}).get("name", scenario_key)
        n_rows = int(meta.get("clean_report", {}).get("kept", analysis["kpis"]["n_valid"]))
        c_body, c_act, c_x = st.columns([1, 0.16, 0.045], vertical_alignment="center", gap="small")
        with c_body:
            with st.container(key="demo_state", border=True):
                st.markdown(
                    ui.demo_notice_html(n_rows=n_rows, scenario_name=scenario_name),
                    unsafe_allow_html=True,
                )
        with c_act:
            if st.button("导入我的数据", key="demo_banner_import", use_container_width=True):
                _go(NAV_DATA)
                st.rerun()
        with c_x:
            if st.button("×", key="dismiss_mode_banner", help="关闭提示（切换场景 / 参数或重新分析后会再次显示）"):
                st.session_state["_banner_dismissed_key"] = banner_key
                st.rerun()
        return

    # 用户数据 + 规则降级：简短提示，非大模型结果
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
        st.selectbox(
            "主题展示数量",
            ["5", "10", "20"],
            format_func=lambda x: f"TOP {x}",
            key="top_n",
            help="只影响图表与表格的展示截断，不重跑大模型；完整主题统计始终按固定标签枚举计算。",
        )
        st.caption("修改后立即生效：只重新统计与展示，不重跑大模型。")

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
        source_text = {"demo": "示例数据（合成）", "upload": "上传文件", "paste": "粘贴文本"}.get(
            str(st.session_state.get("source", "demo")), "上传数据"
        )
        raw_n = len(st.session_state.get("raw_df", []))
        st.markdown(
            f"**数据来源**<br>`{source_text}` · 原始 {raw_n} 条", unsafe_allow_html=True
        )
    with col_mode:
        if analysis is not None:
            meta = analysis["meta"]
            if meta.get("mode") == "llm":
                mode_text = f"大模型：{meta.get('model', '-')}"
            elif meta.get("fallback_from") == "llm":
                mode_text = "规则兜底（大模型调用失败）"
            elif (
                st.session_state.get("result_source") == "demo_precomputed"
                and llm["configured"]
            ):
                # 已配置 Key 时示例仍展示预计算规则结果，避免误标成「无 Key」
                mode_text = "示例预计算（规则结果）"
            else:
                mode_text = "规则降级（无 Key）"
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
            icon=":material/download:",
            help="合并看板结论、周期对比、周报、任务清单与数据附录的完整 Markdown 报告",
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
        font=dict(size=12, color="#334155"),
        showlegend=False,
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#E2E8F0", font=dict(size=12, color="#1F2937")),
    )
    return fig


def _rgba(hex_color: str, alpha: float) -> str:
    """#RRGGBB -> rgba(r,g,b,alpha)，用于筛选高亮时弱化未选中的系列。"""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return hex_color
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _chart_sentiment(sentiment: dict, active_label: str | None = None) -> go.Figure:
    labels = sentiment["labels"]
    counts = sentiment["counts"]
    pcts = sentiment["pcts"]
    colors = sentiment["colors"]
    active = active_label if active_label in labels else None
    marker_colors = [
        (colors[i] if (active is None or lab == active) else _rgba(colors[i], 0.22))
        for i, lab in enumerate(labels)
    ]
    total = sum(counts)
    if active is not None:
        idx = labels.index(active)
        center = f"<b>{labels[idx]}</b><br>{pcts[idx]}%"
    else:
        center = f"<b>{total}</b><br>有效评论"
    fig = go.Figure(
        go.Pie(
            labels=labels,
            values=counts,
            hole=0.58,
            sort=False,
            direction="clockwise",
            marker=dict(colors=marker_colors, line=dict(color="#FFFFFF", width=2)),
            texttemplate="%{label}<br>%{percent}",
            textposition="outside",
            textfont=dict(size=12),
            hovertemplate="<b>%{label}</b><br>条数：%{value} 条<br>占比：%{percent}<extra></extra>",
        )
    )
    fig.update_layout(
        showlegend=False,
        annotations=[dict(text=center, x=0.5, y=0.5, showarrow=False, font=dict(size=14, color="#334155"))],
    )
    return _base_layout(fig, height=300)


def _chart_themes(themes_top: list[dict], n_valid: int, selected_topic: str | None = None) -> go.Figure:
    ordered = list(reversed(themes_top))
    topics = [t["topic"] for t in ordered]
    vals = [t["mentions"] for t in ordered]
    n = max(int(n_valid or 0), 1)
    custom = [
        [
            t["negative"],
            t["neg_rate"],
            t["priority_score"],
            round(t["mentions"] / n * 100, 1),
            t["positive"],
            t["neutral"],
        ]
        for t in ordered
    ]
    if selected_topic:
        colors = [COLOR_ACCENT if t["topic"] == selected_topic else _rgba(COLOR_ACCENT, 0.22) for t in ordered]
    else:
        colors = [COLOR_ACCENT for _ in ordered]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=topics,
            orientation="h",
            marker=dict(color=colors),
            text=vals,
            textposition="outside",
            cliponaxis=False,
            customdata=custom,
            hovertemplate="<b>%{y}</b><br>提及 %{x} 条 · 占有效评论 %{customdata[3]}%<br>"
            "负面 %{customdata[0]} 条 · 负面提及率 %{customdata[1]}%<br>"
            "正向 %{customdata[4]} 条 · 中性 %{customdata[5]} 条 · 优先级分 %{customdata[2]}<extra></extra>",
        )
    )
    xmax = max(vals) if vals else 1
    fig.update_xaxes(range=[0, xmax * 1.2], title=None, showgrid=True, gridcolor="rgba(128,128,128,0.12)")
    fig.update_yaxes(title=None, automargin=True)
    return _base_layout(fig, height=330)


def _chart_trend(trend: dict, baseline_rate: float | None = None) -> go.Figure:
    """双轴趋势：条数用实线；当日负面率用虚线 + 半透明面积；7 日均线用点线；异常日菱形标记。

    baseline_rate 给定时在右侧负面率轴画一条整体基线虚线，便于判断某日是否越线。
    """
    days = trend["days"]
    dates = [d["date"] for d in days]
    pos = [d["positive"] for d in days]
    neu = [d["neutral"] for d in days]
    neg = [d["negative"] for d in days]
    total = [d["total"] for d in days]
    precise_rate = [round(d["negative"] / d["total"] * 100, 2) if d["total"] else 0.0 for d in days]
    rate = [d["neg_rate"] for d in days]
    rate_7d = [d["neg_rate_7d"] for d in days]
    custom = [[p, n_, g, t, r] for p, n_, g, t, r in zip(pos, neu, neg, total, precise_rate)]

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=dates, y=pos, name="正向条数", mode="lines+markers",
            line=dict(color=COLOR_POS, width=2.2, dash="solid"), marker=dict(size=5),
            customdata=custom, hovertemplate="%{y} 条<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates, y=neu, name="中性条数", mode="lines+markers",
            line=dict(color=COLOR_NEU, width=1.6, dash="solid"), marker=dict(size=4),
            customdata=custom, hovertemplate="%{y} 条<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates, y=neg, name="负向条数", mode="lines+markers",
            line=dict(color=COLOR_NEG, width=2.2, dash="solid"), marker=dict(size=5),
            customdata=custom, hovertemplate="%{y} 条<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates, y=rate, name="当日负面率", mode="lines",
            line=dict(color="#B45309", width=1.8, dash="dash"),
            fill="tozeroy", fillcolor="rgba(180,83,9,0.09)",
            customdata=custom,
            hovertemplate="%{y}%（精确 %{customdata[4]}%；当日 %{customdata[3]} 条：正 %{customdata[0]} / 中 %{customdata[1]} / 负 %{customdata[2]}）<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.add_trace(
        go.Scatter(
            x=dates, y=rate_7d, name="负面率7日均线", mode="lines",
            line=dict(color="#64748B", width=1.5, dash="dot"),
            hovertemplate="%{y}%<extra></extra>",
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
                hovertemplate="负面 %{y} 条（异常日）<extra></extra>",
            ),
            secondary_y=False,
        )
    fig.update_layout(
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
            font=dict(size=11), itemclick="toggle", itemdoubleclick="toggleothers",
        ),
        hovermode="x unified",
    )
    fig.update_yaxes(title_text="条数", secondary_y=False, rangemode="tozero", gridcolor="rgba(128,128,128,0.12)")
    fig.update_yaxes(title_text="负面率 %", secondary_y=True, rangemode="tozero", showgrid=False)
    fig.update_xaxes(title=None, tickangle=-30)
    if baseline_rate is not None:
        fig.add_shape(
            type="line",
            xref="x domain",
            x0=0,
            x1=1,
            yref="y2",
            y0=baseline_rate,
            y1=baseline_rate,
            line=dict(color="#64748B", width=1.3, dash="dot"),
        )
        fig.add_annotation(
            xref="x domain",
            x=0.01,
            yref="y2",
            y=baseline_rate,
            yanchor="bottom",
            xanchor="left",
            text=f"整体基线 {baseline_rate}%",
            showarrow=False,
            font=dict(size=11, color="#64748B"),
            bgcolor="rgba(255,255,255,0.72)",
        )
    return _base_layout(fig, height=340)


def _chart_pains(pains_top: list[dict], n_valid: int, selected_topic: str | None = None) -> go.Figure:
    """负面痛点横向条形：默认按业务优先级排序，TOP1 高优痛点用实色高亮，其余弱化。"""
    ordered = list(reversed(pains_top))
    topics = [t["topic"] for t in ordered]
    vals = [t["negative"] for t in ordered]
    n = max(int(n_valid or 0), 1)
    custom = [
        [t["mentions"], t["neg_rate"], t["priority_score"], round(t["mentions"] / n * 100, 1), t.get("tier", "体验型")]
        for t in ordered
    ]
    top_topic = pains_top[0]["topic"] if pains_top else None
    if selected_topic:
        colors = [COLOR_NEG if t["topic"] == selected_topic else _rgba(COLOR_NEG, 0.22) for t in ordered]
    else:
        colors = [COLOR_NEG if t["topic"] == top_topic else _rgba(COLOR_NEG, 0.38) for t in ordered]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=topics,
            orientation="h",
            marker=dict(color=colors),
            text=vals,
            textposition="outside",
            cliponaxis=False,
            customdata=custom,
            hovertemplate="<b>%{y}</b> · %{customdata[4]}<br>负面 %{x} 条 · 占有效评论 %{customdata[3]}%<br>"
            "提及 %{customdata[0]} 条 · 负面提及率 %{customdata[1]}%<br>优先级分 %{customdata[2]}<extra></extra>",
        )
    )
    xmax = max(vals) if vals else 1
    fig.update_xaxes(range=[0, xmax * 1.2], title=None, showgrid=True, gridcolor="rgba(128,128,128,0.12)")
    fig.update_yaxes(title=None, automargin=True)
    return _base_layout(fig, height=330)


def _selected_topic_from_event(ev: object) -> str | None:
    """从 st.plotly_chart(on_select="rerun") 的返回中取被点击条形的主题名。"""
    try:
        sel = getattr(ev, "selection", None)
        if sel is None and isinstance(ev, dict):
            sel = ev.get("selection")
        points = getattr(sel, "points", None)
        if points is None and isinstance(sel, dict):
            points = sel.get("points")
        if points is None and isinstance(sel, (list, tuple)):
            points = sel
        if not points:
            return None
        p = points[0]
        if isinstance(p, dict):
            y = p.get("y")
        else:
            y = getattr(p, "y", None)
            if y is None and hasattr(p, "get"):
                y = p.get("y")
        return str(y) if y is not None else None
    except Exception:
        return None


def _topic_snippets(
    payload: dict,
    aspects_by_review: dict[str, list[dict]],
    mentions_ids: list[str],
    topic: str,
    limit: int = 2,
    keywords: list[str] | None = None,
) -> list[dict]:
    """摘要表行内展开用的原文片段（按提及顺序取前 limit 条，带证据高亮）。"""
    reviews_by_id = {str(r.get("review_id")): r for r in payload.get("reviews", [])}
    out: list[dict] = []
    for rid in mentions_ids:
        rid = str(rid)
        r = reviews_by_id.get(rid)
        if r is None:
            continue
        mine = [a for a in aspects_by_review.get(rid, []) if a.get("aspect") == topic]
        if not mine:
            continue
        senti_key = str(r.get("overall_sentiment", "neutral"))
        evs = [str(a.get("evidence", "")) for a in mine if a.get("evidence")]
        content = str(r.get("content", ""))
        out.append(
            {
                "review_id": rid,
                "date": r.get("date", ""),
                "senti_key": senti_key,
                "senti_label": SENT_CN.get(senti_key, senti_key),
                "content_html": ui.highlight_text(content, evs, keywords),
                "copy_text": content,
            }
        )
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 导航
# ---------------------------------------------------------------------------
def _go(page: str) -> None:
    """请求跳转到指定功能区，并让下一次渲染回到页面顶部（避免沿用旧滚动位置落在中段）。"""
    st.session_state["_go_nav"] = page
    st.session_state["_scroll_top_pending"] = True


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
                icon=":material/upload_file:",
                help="上传评论 CSV / Excel 或粘贴文本：进入「数据导入」工作台，上传后点「开始分析」即可切换看板",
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
        st.info("当前还没有分析结果。请到「数据导入」上传评论 CSV / Excel 或加载示例数据，然后点击「开始分析」。")
        if st.button("去「数据导入」", type="primary"):
            _go(NAV_DATA)
            st.rerun()
        return

    if st.session_state.get("_analysis_notice"):
        st.success(st.session_state.pop("_analysis_notice"))

    payload = _effective_payload() or {}
    mode = norm_sentiment_mode(st.session_state.sentiment_mode)
    top_n = int(st.session_state.top_n)

    # ---- 处理图表点击 / 跳转产生的待应用状态（必须早于控件创建） ----
    pending_senti = st.session_state.pop("_dash_pending_sentiment", None)
    if pending_senti is not None:
        st.session_state["dash_sentiment"] = pending_senti
    pending_topic = st.session_state.pop("_dash_pending_topic", None)
    if pending_topic is not None:
        st.session_state["dash_topic"] = pending_topic
    pending_drill = st.session_state.pop("_dash_pending_drill_topic", None)

    senti_options = _sentiment_filter_options(mode)
    if st.session_state.get("dash_sentiment") not in senti_options:
        st.session_state["dash_sentiment"] = SENTI_ALL
    senti_label = str(st.session_state.get("dash_sentiment") or SENTI_ALL)

    # ---- 关键词 + 时间范围（全部筛选叠加后作用于主题排行 / 痛点 / 摘要 / 原文） ----
    kw = str(st.session_state.get("dash_keyword") or "").strip()
    kw_list = keyword_tokens(kw)
    bounds = payload_date_bounds(payload)
    st.session_state["_date_bounds"] = bounds
    date_str: tuple[str, str] | None = None
    date_active = False
    start_d = end_d = None
    if bounds:
        if "dash_date_range" not in st.session_state:
            st.session_state["dash_date_range"] = bounds
        raw_range = st.session_state.get("dash_date_range")
        if isinstance(raw_range, (tuple, list)) and len(raw_range) >= 1 and isinstance(raw_range[0], date):
            start_d = raw_range[0]
            end_d = raw_range[1] if len(raw_range) > 1 and isinstance(raw_range[1], date) else raw_range[0]
            if start_d > end_d:
                start_d, end_d = end_d, start_d
        if start_d is None or end_d is None or start_d < bounds[0] or end_d > bounds[1]:
            st.session_state["dash_date_range"] = bounds
            start_d, end_d = bounds
        date_active = (start_d, end_d) != bounds
        if date_active:
            date_str = (start_d.isoformat(), end_d.isoformat())

    scoped = _get_scoped_analysis(analysis, payload, senti_label, date_str, kw, mode, top_n)
    valid_topics = [t["topic"] for t in scoped["themes"]]
    topic_options = [ALL_TOPICS] + valid_topics
    if st.session_state.get("dash_topic") not in topic_options:
        st.session_state["dash_topic"] = ALL_TOPICS
    topic_label = str(st.session_state.get("dash_topic") or ALL_TOPICS)
    senti_active = senti_label != SENTI_ALL
    topic_active = topic_label != ALL_TOPICS
    keyword_active = bool(kw_list)

    _mode_banner(analysis)
    k = analysis["kpis"]
    q = analysis["qoq"]
    trend = analysis["trend"]

    # ---- 当前筛选结果导出数据（评论级明细；带会话内缓存） ----
    filtered_payload = _filter_payload(
        payload,
        senti_label if senti_active else None,
        topic_label if topic_active else None,
        date_range=date_str,
        keyword=kw or None,
    )
    filtered_df = reviews_dataframe(filtered_payload)
    n_hit = len(filtered_df)
    n_total = k["n_valid"]
    scenario_key = st.session_state.get("scenario_key", "demo")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    date_note = f"{date_str[0]} ~ {date_str[1]}" if date_str else "全部时间"
    export_key = (
        f"{analysis['meta'].get('run_id')}:{senti_label}:{topic_label}:{date_note}:{kw}:{n_hit}:"
        f"{st.session_state.get('_calib_sig', '')}"
    )
    exp_cache = st.session_state.get("_dash_export_cache")
    if not isinstance(exp_cache, dict) or exp_cache.get("key") != export_key:
        notes = {
            "场景": SCENARIOS.get(scenario_key, {}).get("name", scenario_key),
            "情感筛选": senti_label,
            "主题筛选": topic_label,
            "时间范围": date_note,
            "关键词": kw or "（无）",
            "命中评论数": n_hit,
            "有效评论总数": n_total,
            "运行模式": "大模型" if analysis["meta"].get("mode") == "llm" else "规则降级",
            "导出时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "说明": "当前筛选条件下的评论级明细；CSV 为 UTF-8-SIG，Excel 含本说明页。",
        }
        exp_cache = {
            "key": export_key,
            "csv": filtered_df.to_csv(index=False).encode("utf-8-sig"),
            "xlsx": excel_bytes(filtered_df, notes),
        }
        st.session_state["_dash_export_cache"] = exp_cache

    # ---- L1 智能舆情洞察摘要（阅读顺序第一位：结论 → 筛选 → 指标 → 图表 → 明细） ----
    # 先按当前会话筛选状态计算洞察范围，保证摘要卡片渲染在全局筛选条之前
    scope_payload = _filter_payload(
        payload,
        senti_label if senti_active else None,
        None,
        date_range=date_str,
        keyword=kw or None,
    )
    pri_pains = prioritize_pains(scoped, scope_payload, analysis["meta"].get("scenario"), limit=8)
    scope_bits: list[str] = []
    if senti_active:
        scope_bits.append(senti_label)
    if date_active and start_d and end_d:
        scope_bits.append(f"{start_d:%m-%d}~{end_d:%m-%d}")
    if keyword_active:
        scope_bits.append(f"关键词「{kw}」")
    scope_note = "范围：" + (" · ".join(scope_bits) if scope_bits else "全部评论")
    brief_scope = "全部评论" if not scope_bits else "当前筛选：" + " · ".join(scope_bits)
    cmp_for_brief = _current_compare(scope_payload, mode)
    brief_sig = f"{senti_label}:{date_str}:{kw}:{mode}:{top_n}"
    brief = _get_insight_brief(
        scoped,
        scope_payload,
        comparison=cmp_for_brief,
        scope_label=brief_scope,
        cache_sig=brief_sig,
    )
    if n_hit > 0:
        with st.container(key="sec_insight"):
            if brief.get("_pending"):
                _insight_brief_pending_fragment(
                    scoped,
                    scope_payload,
                    comparison=cmp_for_brief,
                    scope_label=brief_scope,
                    cache_sig=brief_sig,
                )
            else:
                st.markdown(ui.insight_brief_html(brief), unsafe_allow_html=True)

    # ---- 全局筛选条（情感 / 主题 / 关键词 / 时间）+ 命中状态 + 导出 ----
    with st.container(key="dash_filter_card", border=True):
        f1, f2, f3 = st.columns([2.0, 1.45, 1.95], vertical_alignment="bottom")
        with f1:
            st.segmented_control(
                "情感筛选",
                senti_options,
                key="dash_sentiment",
                help="按 AI 整体情感筛选下方模块；也可点击情感环形图下方的色块图例。",
            )
        with f2:
            st.selectbox(
                "主题筛选",
                topic_options,
                key="dash_topic",
                on_change=_on_topic_select,
                help="选中主题后：摘要表只保留该主题、下方原文页签自动切到该主题，排行图中高亮该条形；点击排行条形也可筛选。",
            )
        with f3:
            st.text_input(
                "关键词搜索",
                key="dash_keyword",
                icon=":material/search:",
                placeholder="如：节奏 演员（空格分隔 = 同时包含）",
                help="在评论原文中做大小写不敏感的子串搜索；多个关键词用空格分隔需同时出现。命中原文以蓝色高亮，并联动主题排行、痛点、摘要表与原文依据。",
            )
        g1, g2, g3 = st.columns([1.5, 1.85, 1.75], vertical_alignment="center")
        with g1:
            if bounds:
                st.date_input(
                    "时间范围",
                    min_value=bounds[0],
                    max_value=bounds[1],
                    key="dash_date_range",
                    format="YYYY-MM-DD",
                    help="按评论日期筛选（含起止日）；无日期的评论在启用时间筛选时不计入。",
                )
            else:
                st.caption("当前数据无有效评论时间，时间筛选未启用")
        with g2:
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                st.markdown(
                    f'<span class="rl-filter-count">命中 <b>{n_hit}</b> / {n_total} 条</span>',
                    unsafe_allow_html=True,
                )
                if senti_active:
                    st.button(
                        f"情感：{senti_label} ✕",
                        key="chip_remove_senti",
                        on_click=_clear_dash_sentiment,
                        help="点击移除情感筛选",
                    )
                if topic_active:
                    st.button(
                        f"主题：{topic_label} ✕",
                        key="chip_remove_topic",
                        on_click=_clear_dash_topic,
                        help="点击移除主题筛选",
                    )
                if date_active and start_d and end_d:
                    date_chip = (
                        f"时间：{start_d:%m-%d}~{end_d:%m-%d} ✕"
                        if start_d.year == end_d.year
                        else f"时间：{start_d}~{end_d} ✕"
                    )
                    st.button(date_chip, key="chip_remove_date", on_click=_clear_dash_date, help="点击移除时间筛选")
                if keyword_active:
                    short_kw = kw if len(kw) <= 14 else kw[:13] + "…"
                    st.button(
                        f"关键词：{short_kw} ✕",
                        key="chip_remove_keyword",
                        on_click=_clear_dash_keyword,
                        help="点击移除关键词搜索",
                    )
                if senti_active or topic_active or date_active or keyword_active:
                    st.button(
                        "清除全部",
                        key="chip_clear_all",
                        on_click=_clear_dash_filters,
                        help="一键清除全部筛选条件",
                    )
                else:
                    st.markdown('<span class="rl-filter-hint">未设置筛选</span>', unsafe_allow_html=True)
        with g3:
            with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center", gap="small"):
                st.download_button(
                    "导出 CSV",
                    data=exp_cache["csv"],
                    file_name=f"reviewlens_{scenario_key}_filtered_{n_hit}条_{stamp}.csv",
                    mime="text/csv",
                    key="dl_filtered_csv",
                    icon=":material/download:",
                    help="导出当前筛选结果的评论级明细（UTF-8-SIG，Excel 可直接打开）",
                )
                st.download_button(
                    "导出 Excel",
                    data=exp_cache["xlsx"],
                    file_name=f"reviewlens_{scenario_key}_filtered_{n_hit}条_{stamp}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="dl_filtered_xlsx",
                    icon=":material/table_view:",
                    help="导出当前筛选结果为 .xlsx（含「筛选结果」与「筛选说明」两个工作表）",
                )

    if n_hit == 0:
        with st.container(key="dash_empty", border=True):
            st.markdown(
                ui.empty_state_html("当前筛选条件下没有命中评论", "尝试减少关键词、放宽时间范围，或清除筛选条件"),
                unsafe_allow_html=True,
            )
            st.button("清除全部筛选", key="empty_clear_all", on_click=_clear_dash_filters)
        return

    # ---- L2 KPI 交互卡片（全量口径；点击滚动并高亮对应模块） ----
    delta_html = ""
    if q.get("available"):
        delta = float(q.get("good_delta_pp", 0.0))
        cls = "up" if delta >= 0 else "down"
        arrow = "▲" if delta > 0 else ("▼" if delta < 0 else "■")
        delta_html = f'<span class="rl-kpi-delta {cls}">{arrow} {abs(delta):.1f}pp</span>'
    tt = k.get("top_theme")
    tp = k.get("top_pain")
    share_tt = f"提及 {tt['mentions']} 条 · 占有效评论 {tt['mentions'] / max(k['n_valid'], 1) * 100:.1f}%" if tt else "暂无明确主题"
    kpi_cards = [
        {
            "label": "有效评论数",
            "value": str(k["n_valid"]),
            "unit": "条",
            "label_value": f"{k['n_valid']} 条",
            "sub": f"原始 {k['n_raw']} 条 · 失败跳过 {k['n_skipped']} 条",
            "target": "sec_drilldown",
        },
        {
            "label": "整体好评率",
            "value": f"{k['good_rate']}%",
            "label_value": f"{k['good_rate']}%",
            "delta_html": delta_html,
            "sub": (
                f"好评 = 正向 + 中性（{k['good_count']}/{k['n_valid']}）"
                if k["mode"] == "two"
                else f"正向 / 有效评论数（{k['good_count']}/{k['n_valid']}）"
            ),
            "target": "sec_sentiment",
        },
        {
            "label": "高频核心主题 TOP1",
            "value": tt["topic"] if tt else "—",
            "value_class": "topic",
            "label_value": tt["topic"] if tt else "暂无",
            "sub": share_tt,
            "target": "sec_themes",
        },
        {
            "label": "最高发负面痛点",
            "value": tp["topic"] if tp else "—",
            "value_class": "topic",
            "label_value": tp["topic"] if tp else "暂无",
            "sub": (
                f"负面 {tp['negative']} 条 · 负面提及率 {tp['neg_rate']}%（{tp['negative']}/{tp['mentions']}）"
                if tp
                else "未识别到负面痛点"
            ),
            "target": "sec_pains",
        },
    ]
    st.markdown(ui.kpi_grid_html(kpi_cards), unsafe_allow_html=True)

    eff = k["efficiency"]
    st.markdown(
        ui.efficiency_strip_html(
            n=eff["n"],
            actual_text=format_seconds(eff["actual_seconds"]),
            manual_text=format_seconds(eff["manual_seconds"]),
            multiple_text=_fmt_multiple(eff["multiple"]),
            mode=str(eff["mode"]),
        ),
        unsafe_allow_html=True,
    )

    # ---- 环比 + 异常预警（全量口径，空状态弱化展示） ----
    ctx1, ctx2 = st.columns([1.05, 1.65])
    with ctx1:
        with st.container(key="context_qoq", border=True):
            st.markdown("##### 环比 <span style='font-size:12px;font-weight:400;color:#94A3B8'>后 50% vs 前 50%</span>", unsafe_allow_html=True)
            if q.get("available"):
                direction = "上升" if q["neg_delta_pp"] > 0 else ("下降" if q["neg_delta_pp"] < 0 else "持平")
                st.markdown(
                    f"负面率 **{q['neg_before']}% → {q['neg_after']}%**（{direction} {abs(q['neg_delta_pp']):.1f}pp）  \n"
                    f"好评率 **{q['good_before']}% → {q['good_after']}%**（{q['good_delta_pp']:+.1f}pp）"
                )
                st.caption(f"前后各 {q['n_before']} / {q['n_after']} 条 · 全量口径")
            else:
                st.markdown(ui.empty_state_html("环比未计算", q.get("reason", "样本不足")), unsafe_allow_html=True)
    with ctx2:
        with st.container(key="context_alert", border=True):
            st.markdown("##### 异常预警 <span style='font-size:12px;font-weight:400;color:#94A3B8'>按日负面率 vs 前 28~7 天基线</span>", unsafe_allow_html=True)
            if trend["anomalies"]:
                st.warning("异常预警：" + "；".join(
                    f"{a['date']} 负面率 {a['neg_rate']}%（基线 {a['baseline']}%，+{a['rise_pp']}pp，z={a['z']}，n={a['total']}）"
                    for a in trend["anomalies"]
                ))
            else:
                st.markdown(
                    ui.empty_state_html("未检测到显著异常", str(trend.get("anomaly_note", "未检测到显著异常"))),
                    unsafe_allow_html=True,
                )

    # ---- 图表区 2×2（可点击条形筛选 / 标准化 Tooltip / 高亮） ----
    pie_scoped = date_active or keyword_active
    pie_sent = scoped["sentiment"] if pie_scoped else analysis["sentiment"]
    pie_caption = f"点击色块图例筛选（再点取消）· {'当前筛选口径' if pie_scoped else '全量口径'} · 悬停看条数 / 占比"
    trend_view = scoped["trend"] if pie_scoped else trend
    trend_scope_caption = "当前筛选口径" if pie_scoped else "全量口径"
    # 图表结论句：确定性拼装（不依赖 LLM），数字全部来自当前口径；
    # 整体负面率作为基线，用于趋势虚线、痛点条与优先级列表的对照。
    base_neg_rate = overall_negative_rate(scoped["sentiment"])
    trend_baseline = overall_negative_rate(scoped["sentiment"] if pie_scoped else analysis["sentiment"])
    take_sentiment = takeaway_sentiment(pie_sent)
    take_themes = takeaway_themes(scoped["themes_top"], pri_pains)
    take_trend = takeaway_trend(trend_view, trend_baseline)
    take_pains = takeaway_pains(pri_pains, base_neg_rate)
    with st.container(key="chart_row_top"):
        r1c1, r1c2 = st.columns(2)
        with r1c1:
            with st.container(key="sec_sentiment", border=True):
                st.markdown("##### 情感占比")
                st.caption(pie_caption)
                st.markdown(ui.chart_takeaway_html(take_sentiment), unsafe_allow_html=True)
                active_pie = senti_label if senti_active and senti_label in pie_sent["labels"] else None
                st.plotly_chart(
                    _chart_sentiment(pie_sent, active_pie),
                    width="stretch",
                    config={"displayModeBar": False},
                    key="dash_sentiment_chart",
                )
                s_labels = pie_sent["labels"]
                s_keys = pie_sent["keys"]
                s_counts = pie_sent["counts"]
                s_pcts = pie_sent["pcts"]
                with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                    for lab, skey, cnt, pct in zip(s_labels, s_keys, s_counts, s_pcts):
                        is_active = senti_label == lab
                        st.button(
                            f"{lab} {cnt} 条 · {pct}%",
                            key=f"pie_leg_{skey}",
                            type="primary" if is_active else "secondary",
                            on_click=_toggle_pie_sentiment,
                            args=(lab,),
                            help=f"点击按「{lab}」筛选下方模块；再次点击取消",
                        )
        with r1c2:
            with st.container(key="sec_themes", border=True):
                st.markdown(f"##### 主题提及量排行（TOP {analysis['params']['top_n']}）")
                st.caption(f"{scope_note} · 悬停看提及 / 占比 / 负面 · 点击条形筛选")
                st.markdown(ui.chart_takeaway_html(take_themes), unsafe_allow_html=True)
                if scoped["themes_top"]:
                    themes_ev = st.plotly_chart(
                        _chart_themes(
                            scoped["themes_top"],
                            scoped["kpis"]["n_valid"],
                            topic_label if topic_active else None,
                        ),
                        width="stretch",
                        config={"displayModeBar": False},
                        key="dash_themes_chart",
                        on_select="rerun",
                        selection_mode="points",
                    )
                    clicked_topic = _selected_topic_from_event(themes_ev)
                    if clicked_topic:
                        new_topic = ALL_TOPICS if clicked_topic == topic_label else clicked_topic
                        st.session_state["drawer_topic"] = None if new_topic == ALL_TOPICS else new_topic
                        if new_topic != topic_label:
                            st.session_state["_dash_pending_topic"] = new_topic
                            st.session_state["_dash_pending_drill_topic"] = new_topic
                            st.rerun()
                else:
                    st.markdown(ui.empty_state_html("当前筛选下没有主题数据", "调整情感筛选或清除筛选条件"), unsafe_allow_html=True)

    with st.container(key="chart_row_bottom"):
        r2c1, r2c2 = st.columns(2)
        with r2c1:
            with st.container(key="sec_trend", border=True):
                st.markdown("##### 情感趋势（按日）")
                st.caption(f"{trend_scope_caption} · 实线 = 条数，虚线 + 面积 = 负面率 · 点击图例显隐")
                st.markdown(ui.chart_takeaway_html(take_trend), unsafe_allow_html=True)
                if trend_view["available"]:
                    st.plotly_chart(
                        _chart_trend(trend_view, baseline_rate=trend_baseline),
                        width="stretch",
                        config={"displayModeBar": False},
                        key="dash_trend_chart",
                    )
                else:
                    st.markdown(ui.empty_state_html("趋势图不可用", trend_view.get("reason", "缺少评论时间字段")), unsafe_allow_html=True)
        with r2c2:
            with st.container(key="sec_pains", border=True):
                st.markdown("##### 负面痛点排行 <span class='rl-sub'>按业务优先级：阻断 &gt; 体验 &gt; 建议</span>", unsafe_allow_html=True)
                st.caption(
                    f"{scope_note} · 基线 = 整体负面率 {base_neg_rate}% · 悬停看分级 / 负面 / 提及 / 负面率 · 点击条形筛选并打开右侧洞察"
                )
                st.markdown(ui.chart_takeaway_html(take_pains), unsafe_allow_html=True)
                if pri_pains:
                    pains_ev = st.plotly_chart(
                        _chart_pains(
                            pri_pains,
                            scoped["kpis"]["n_valid"],
                            topic_label if topic_active else None,
                        ),
                        width="stretch",
                        config={"displayModeBar": False},
                        key="dash_pains_chart",
                        on_select="rerun",
                        selection_mode="points",
                    )
                    clicked_pain = _selected_topic_from_event(pains_ev)
                    if clicked_pain:
                        new_topic = ALL_TOPICS if clicked_pain == topic_label else clicked_pain
                        st.session_state["drawer_topic"] = None if new_topic == ALL_TOPICS else new_topic
                        if new_topic != topic_label:
                            st.session_state["_dash_pending_topic"] = new_topic
                            st.session_state["_dash_pending_drill_topic"] = new_topic
                            st.rerun()
                else:
                    st.markdown(ui.empty_state_html("当前筛选下未识别到负面痛点", "清除筛选查看全部"), unsafe_allow_html=True)

    # ---- 周期对比：当前期 vs 基准期（回答「版本前后 / 两个时段口碑变好还是变差」） ----
    cmp_defaults = default_compare_ranges(payload)
    if cmp_defaults and bounds:
        for cmp_key, fallback in (("cmp_cur", cmp_defaults["current"]), ("cmp_base", cmp_defaults["base"])):
            val = st.session_state.get(cmp_key)
            valid = isinstance(val, (tuple, list)) and len(val) >= 1 and isinstance(val[0], date)
            if valid:
                s0 = val[0]
                e0 = val[1] if len(val) > 1 and isinstance(val[1], date) else val[0]
                if s0 > e0:
                    s0, e0 = e0, s0
                valid = bounds[0] <= s0 and e0 <= bounds[1]
            if not valid:
                st.session_state[cmp_key] = (date.fromisoformat(fallback[0]), date.fromisoformat(fallback[1]))
        cmp_ranges = _compare_ranges(payload)
        cmp_res = compare_periods(payload, cmp_ranges[0], cmp_ranges[1], mode) if cmp_ranges else {"available": False, "reason": "时间跨度不足"}
        with st.container(key="sec_compare", border=True):
            ch_l, ch_r = st.columns([1.05, 2.5], vertical_alignment="bottom")
            with ch_l:
                st.markdown("##### 周期对比 <span class='rl-sub'>版本前后 / 时段变化</span>", unsafe_allow_html=True)
                st.caption("选择两个时段，自动判断口碑变化")
            with ch_r:
                cc1, cc2 = st.columns(2)
                with cc1:
                    st.date_input("当前期", min_value=bounds[0], max_value=bounds[1], key="cmp_cur", format="YYYY-MM-DD")
                with cc2:
                    st.date_input("基准期", min_value=bounds[0], max_value=bounds[1], key="cmp_base", format="YYYY-MM-DD")
            st.markdown(ui.period_compare_html(cmp_res), unsafe_allow_html=True)

    # ---- L3 负面痛点业务优先级列表（阻断型 > 体验型 > 建议型 + 原声 + 建议动作） ----
    with st.container(key="sec_priority", border=True):
        st.markdown("##### 负面痛点业务优先级 <span class='rl-sub'>阻断型 &gt; 体验型 &gt; 建议型 · 同级按优先级分排序</span>", unsafe_allow_html=True)
        st.caption("展示负面痛点分级、典型用户原声与建议动作；点击上方痛点条形或主题排行条形，可打开右侧主题洞察抽屉。")
        st.markdown(
            ui.priority_list_html(
                pri_pains[:6],
                selected_topic=topic_label if topic_active else None,
                baseline_rate=base_neg_rate,
            ),
            unsafe_allow_html=True,
        )

    # ---- L4 高频观点摘要表（纯前端排序 / 行内展开 / 拖拽列宽） ----
    summaries = st.session_state.get("theme_summaries") or {}
    scoped_payload = scope_payload
    aspects_by_review: dict[str, list[dict]] = defaultdict(list)
    for a in scoped_payload.get("aspects", []):
        aspects_by_review[str(a.get("review_id"))].append(a)
    if topic_active:
        chosen = next((t for t in scoped["themes"] if t["topic"] == topic_label), None)
        base_themes = [chosen] if chosen else []
    else:
        base_themes = list(scoped["themes_top"])
    summary_rows: list[dict] = []
    snippets_by_topic: dict[str, list[dict]] = {}
    for t in base_themes:
        if t["positive"] >= t["negative"] and t["positive"] > 0:
            dom_label, dom_cls = "正向", "pos"
        elif t["negative"] > 0:
            dom_label, dom_cls = "负向", "neg"
        else:
            dom_label, dom_cls = "中性", "neu"
        s_item = summaries.get(t["topic"]) or {}
        summary_rows.append(
            {
                "topic": t["topic"],
                "group": t["group"],
                "senti_label": dom_label,
                "senti_cls": dom_cls,
                "summary": s_item.get("summary") or t["summary"],
                "mentions": t["mentions"],
                "negative": t["negative"],
            }
        )
        snippets_by_topic[t["topic"]] = _topic_snippets(
            scoped_payload, aspects_by_review, t.get("mentions_ids", []), t["topic"], limit=2, keywords=kw_list
        )

    with st.container(key="sec_summary", border=True):
        st.markdown("##### 高频观点摘要")
        st.caption("点击表头排序 · 点击行内联展开原文片段 · 拖拽表头右缘调整列宽")
        if summary_rows:
            st.markdown(
                ui.summary_table_html(summary_rows, snippets_by_topic, selected_topic=topic_label if topic_active else None),
                unsafe_allow_html=True,
            )
            src_label = "AI 生成（行动中心已生成主题摘要）" if summaries else "离线模板（基于该主题最高频原文证据片段）"
            extra_bits = []
            if senti_active:
                extra_bits.append(f"情感：{senti_label}")
            if topic_active:
                extra_bits.append(f"主题：{topic_label}")
            if keyword_active:
                extra_bits.append(f"关键词：{kw}")
            if date_active and start_d and end_d:
                extra_bits.append(f"时间：{start_d:%m-%d}~{end_d:%m-%d}")
            extra = (" · 当前筛选：" + " / ".join(extra_bits)) if extra_bits else ""
            st.caption(f"摘要来源：{src_label} · 共 {len(summary_rows)} 个主题{extra}。")
        else:
            st.markdown(ui.empty_state_html("当前筛选下暂无主题摘要", "清除筛选或调整情感筛选后查看"), unsafe_allow_html=True)

    # ---- 原文依据：横向主题页签 + 证据高亮 + 复制原文 + 分页 ----
    tab_themes = list(scoped["themes_top"])
    if topic_active:
        chosen = next((t for t in scoped["themes"] if t["topic"] == topic_label), None)
        if chosen and all(t["topic"] != topic_label for t in tab_themes):
            tab_themes.append(chosen)
    with st.container(key="sec_drilldown", border=True):
        st.markdown("##### 原文依据与评论明细 <span class='rl-sub'>L5 · 默认折叠，溯源时展开</span>", unsafe_allow_html=True)
        st.caption("横向主题页签切换 · 黄色 = 主题证据，蓝色 = 搜索关键词 · 逐条复制原文 · 每页 6 条分页")
        with st.expander("展开主题页签与评论明细", expanded=bool(st.session_state.get("drawer_topic"))):
            if not tab_themes:
                st.markdown(ui.empty_state_html("当前筛选下没有可下钻的主题", "清除筛选后查看全部原文依据"), unsafe_allow_html=True)
                return
            tab_labels = [t["topic"] for t in tab_themes]
            if pending_drill in tab_labels:
                st.session_state["drill_tabs"] = pending_drill
            elif st.session_state.get("drill_tabs") not in tab_labels:
                st.session_state["drill_tabs"] = tab_labels[0]
            tabs = st.tabs(tab_labels, key="drill_tabs", on_change="rerun")
            reviews_by_id = {str(r.get("review_id")): r for r in scoped_payload.get("reviews", [])}
            for tab, theme in zip(tabs, tab_themes):
                if getattr(tab, "open", True) is False:
                    continue
                with tab:
                    topic = theme["topic"]
                    st.markdown(
                        f"**{topic}** · 提及 {theme['mentions']} 条（正向 {theme['positive']} / 中性 {theme['neutral']} / 负向 {theme['negative']}）"
                        f" · 负面提及率 {theme['neg_rate']}% · 优先级分 {theme['priority_score']} · 平均置信度 {theme['avg_confidence']}"
                    )
                    ctrl1, ctrl2 = st.columns([1.0, 2.1], vertical_alignment="center")
                    with ctrl1:
                        only_neg = st.checkbox(
                            "仅看负面评论",
                            key=f"drill_neg_{topic}",
                            on_change=_on_only_neg_change,
                            args=(topic,),
                        )
                    items: list[tuple[dict, list[dict]]] = []
                    for rid in sorted(theme.get("mentions_ids", [])):
                        rid = str(rid)
                        r = reviews_by_id.get(rid)
                        if r is None:
                            continue
                        mine = [a for a in aspects_by_review.get(rid, []) if a.get("aspect") == topic]
                        if not mine:
                            continue
                        if only_neg and not any(a.get("sentiment") == "negative" for a in mine):
                            continue
                        items.append((r, mine))
                    pages = max(1, (len(items) + DRILL_PAGE_SIZE - 1) // DRILL_PAGE_SIZE)
                    page_key = f"drill_page_{topic}"
                    try:
                        page = int(st.session_state.get(page_key, 1))
                    except (TypeError, ValueError):
                        page = 1
                    page = max(1, min(page, pages))
                    st.session_state[page_key] = page
                    page_items = items[(page - 1) * DRILL_PAGE_SIZE: page * DRILL_PAGE_SIZE]
                    with ctrl2:
                        scope_txt = f"情感范围：{senti_label} · " if senti_active else ""
                        st.caption(
                            f"{scope_txt}命中 {len(items)} 条"
                            + (f" · 第 {page} / {pages} 页" if pages > 1 else "")
                            + " · 证据片段在原文中高亮显示"
                        )
                    if page_items:
                        st.markdown(
                            "".join(ui.review_card_html(r, mine, keywords=kw_list) for r, mine in page_items),
                            unsafe_allow_html=True,
                        )
                    else:
                        st.markdown(ui.empty_state_html("当前条件下没有评论", "取消勾选「仅看负面评论」或调整全局筛选试试"), unsafe_allow_html=True)
                    if pages > 1:
                        p1, p2, p3 = st.columns([0.7, 1.2, 0.7], vertical_alignment="center")
                        with p1:
                            st.button(
                                "上一页",
                                key=f"drill_prev_{topic}",
                                width="stretch",
                                disabled=page <= 1,
                                on_click=_set_page,
                                args=(page_key, page - 1),
                            )
                        with p2:
                            st.caption(f"第 {page} / {pages} 页 · 每页 {DRILL_PAGE_SIZE} 条 · 共 {len(items)} 条")
                        with p3:
                            st.button(
                                "下一页",
                                key=f"drill_next_{topic}",
                                width="stretch",
                                disabled=page >= pages,
                                on_click=_set_page,
                                args=(page_key, page + 1),
                            )

    # ---- 右侧主题洞察抽屉：点击主题/痛点条形或切换主题筛选后滑出（CSS fixed 定位） ----
    drawer_topic = st.session_state.get("drawer_topic")
    if drawer_topic:
        drawer_detail = topic_drawer_detail(
            scoped, scope_payload, str(drawer_topic), analysis["meta"].get("scenario")
        )
        if drawer_detail:
            with st.container(key="drawer_panel"):
                st.markdown(ui.topic_drawer_html(drawer_detail, kw_list), unsafe_allow_html=True)
                with st.container(horizontal=True, horizontal_alignment="right"):
                    st.button("收起详情", key="drawer_close", on_click=_close_drawer, icon=":material/close:")
        else:
            st.session_state.pop("drawer_topic", None)


# ---------------------------------------------------------------------------
# 功能区 2：数据导入（单屏工作台）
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
    _reset_dash_filters()
    _reset_outputs()
    mode_note = "大模型" if meta["mode"] == "llm" else "规则降级"
    source_cn = {"demo": "示例数据", "upload": "上传文件", "paste": "粘贴文本"}.get(
        str(st.session_state.get("source", "demo")), "上传数据"
    )
    if str(st.session_state.get("source", "demo")) == "demo":
        notice = f"已重新分析示例数据（有效 {meta['n_valid']} 条，耗时 {meta['duration_s']} 秒，{mode_note}模式）"
    else:
        notice = (
            f"已切换为你的数据：{source_cn}（有效 {meta['n_valid']} 条，耗时 {meta['duration_s']} 秒，{mode_note}模式）"
        )
    st.session_state["_analysis_notice"] = notice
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


def _fmt_file_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f}MB"
    if n >= 1024:
        return f"{n / 1024:.1f}KB"
    return f"{max(int(n), 0)}B"


def _on_paste_toggle() -> None:
    """展开 / 收起粘贴文本面板（空态下的次级入口）。"""
    st.session_state["paste_open"] = not bool(st.session_state.get("paste_open"))
    st.session_state.pop("_paste_error", None)


def _on_import_paste() -> None:
    """导入粘贴的评论文本：写入待分析数据，页面切到回执态。"""
    pasted = str(st.session_state.get("paste_text") or "")
    try:
        df = text_to_dataframe(pasted)
    except CleaningError as err:
        st.session_state["_paste_error"] = str(err)
        return
    st.session_state.pop("_paste_error", None)
    st.session_state.raw_df = df
    st.session_state.source = "paste"
    st.session_state.upload_sig = f"paste:{len(df)}:{hashlib.md5(pasted.encode('utf-8')).hexdigest()[:8]}"
    st.session_state.result_payload = None
    st.session_state.result_source = None
    st.session_state["paste_open"] = False
    _clear_mapping_keys()
    _reset_outputs()


def _on_replace_upload() -> None:
    """更换文件：丢弃当前待分析上传数据，回到示例数据并重新展示上传框。"""
    _load_demo(st.session_state.scenario_key)


def _on_replace_paste() -> None:
    """重新粘贴：丢弃当前待分析粘贴数据，回到示例数据并直接展开粘贴面板。"""
    _load_demo(st.session_state.scenario_key)
    st.session_state["paste_open"] = True


def _on_use_sample() -> None:
    """用示例数据体验：重新载入示例并直接查看看板。"""
    _load_demo(st.session_state.scenario_key)
    _go(NAV_DASH)


def _on_cancel_import() -> None:
    """取消待分析数据：丢弃上传 / 粘贴内容，回到示例数据看板。"""
    _load_demo(st.session_state.scenario_key)
    _go(NAV_DASH)


def render_data_tab() -> None:
    scenario_key = st.session_state.scenario_key
    llm = get_llm_config()
    source = str(st.session_state.get("source", "demo"))
    raw = st.session_state.get("raw_df")
    columns = [str(c) for c in raw.columns] if raw is not None else []
    rows_raw = len(raw) if raw is not None else 0

    # 页头：标题 + 一句任务说明 + 当前看板状态胶囊
    current_src_cn = {"demo": "示例数据", "upload": "上传文件", "paste": "粘贴文本"}.get(source, "上传数据")
    if st.session_state.get("result_payload") is not None:
        chip, pending_chip = f"当前看板：{current_src_cn} · {rows_raw} 条", False
    else:
        chip, pending_chip = "待分析 · 尚未替换看板", True
    st.markdown(ui.import_header_html(current_label=chip, pending=pending_chip), unsafe_allow_html=True)

    upload_error = st.session_state.pop("_upload_error", "")
    upload_pending = source == "upload" and st.session_state.get("upload_sig") is not None
    paste_pending = source == "paste"

    with st.container(key="import_source_card"):
        if upload_error:
            st.error(f"无法解析该文件：{upload_error}")
        # 上传组件始终保持挂载（上传成功后仅用 CSS 隐藏，保证组件状态不丢）
        with st.container(key="import_source_slot"):
            st.markdown(
                f'<span class="rl-import-flag {"is-uploaded" if (upload_pending or paste_pending) else "is-empty"}"></span>',
                unsafe_allow_html=True,
            )
            uploaded = st.file_uploader(
                "上传评论文件：拖拽 CSV / Excel 到这里，或点击选择文件（支持 .csv / .xlsx，单文件不超过 10MB，必填列为评论内容）",
                type=["csv", "xlsx"],
                key=f"uploader_v{int(st.session_state.get('uploader_version', 0))}",
                label_visibility="collapsed",
            )
        if uploaded is not None:
            sig = f"{uploaded.name}:{uploaded.size}"
            if st.session_state.get("upload_sig") != sig:
                try:
                    suffix = str(uploaded.name).lower().rsplit(".", 1)[-1]
                    df = read_excel_bytes(uploaded.getvalue()) if suffix == "xlsx" else read_csv_bytes(uploaded.getvalue())
                except CleaningError as err:
                    # 解析失败：清空上传组件并就地报错，保留改造前的数据状态
                    st.session_state["_upload_error"] = str(err)
                    st.session_state.uploader_version = int(st.session_state.get("uploader_version", 0)) + 1
                    st.rerun()
                else:
                    st.session_state.raw_df = df
                    st.session_state.source = "upload"
                    st.session_state.upload_sig = sig
                    st.session_state.upload_meta = {"name": str(uploaded.name), "size": int(uploaded.size)}
                    st.session_state.result_payload = None
                    st.session_state.result_source = None
                    st.session_state["paste_open"] = False
                    _clear_mapping_keys()
                    _reset_outputs()
                    st.rerun()

        # 上传处理可能触发 rerun，这里按最新 session_state 重新取一次
        source = str(st.session_state.get("source", "demo"))
        raw = st.session_state.get("raw_df")
        columns = [str(c) for c in raw.columns] if raw is not None else []
        rows_raw = len(raw) if raw is not None else 0
        upload_pending = source == "upload" and st.session_state.get("upload_sig") is not None
        paste_pending = source == "paste"

        if upload_pending or paste_pending:
            # 上传 / 粘贴成功：拖放卡原地收成一封回执
            if upload_pending:
                meta = st.session_state.get("upload_meta") or {}
                title, action_label, action_cb, action_key = (
                    str(meta.get("name") or "已上传文件"),
                    "更换数据",
                    _on_replace_upload,
                    "import_replace_upload",
                )
                bits = [_fmt_file_size(int(meta.get("size") or 0)), f"{rows_raw} 行", f"{len(columns)} 列"]
                sub = "已读取，字段与清洗结果已自动识别"
            else:
                title, action_label, action_cb, action_key = (
                    "粘贴文本",
                    "更换数据",
                    _on_replace_paste,
                    "import_replace_paste",
                )
                bits = [f"{rows_raw} 行", f"{len(columns)} 列"]
                sub = "已按每行一条导入并自动编号，字段与清洗结果已自动识别"
            with st.container(key="import_receipt"):
                rc1, rc2 = st.columns([4.6, 1.1], vertical_alignment="center")
                with rc1:
                    st.markdown(ui.import_receipt_html(title, bits, sub), unsafe_allow_html=True)
                with rc2:
                    st.button(
                        action_label,
                        key=action_key,
                        on_click=action_cb,
                        width="stretch",
                        help="回到导入区，可上传新文件或重新粘贴文本",
                    )
        else:
            # 空态：拖放卡下方三个次级入口（同一主流程外的备选路径）
            with st.container(horizontal=True, gap="small", vertical_alignment="center", key="import_secondary"):
                st.button(
                    "粘贴文本",
                    key="import_paste_toggle",
                    type="tertiary",
                    icon=":material/content_paste:",
                    on_click=_on_paste_toggle,
                    help="没有文件？每行粘贴一条评论，自动编号",
                )
                st.download_button(
                    "下载 CSV 模板",
                    data=_template_csv_bytes(),
                    file_name="reviewlens_template.csv",
                    mime="text/csv",
                    type="tertiary",
                    icon=":material/download:",
                    help="含 5 个标准列（评论ID / 评论内容 / 评论时间 / 评分 / 点赞数）与 3 行示例；填好后在上方上传",
                )
                st.button(
                    "用示例数据体验",
                    key="import_use_sample",
                    type="tertiary",
                    icon=":material/play_circle:",
                    on_click=_on_use_sample,
                    help="重新加载内置示例数据并直接查看看板",
                )
            if st.session_state.get("paste_open"):
                st.text_area(
                    "粘贴评论",
                    key="paste_text",
                    height=110,
                    placeholder="每行一条评论，例如：\n节奏紧凑，演员在线，推荐。\n剧情逻辑有点乱，结尾收得太仓促。",
                    label_visibility="collapsed",
                )
                paste_err = st.session_state.pop("_paste_error", "")
                if paste_err:
                    st.error(paste_err)
                with st.container(horizontal=True, horizontal_alignment="left", gap="small", key="import_paste_actions"):
                    st.button(
                        "导入粘贴文本并继续",
                        key="btn_import_paste",
                        type="primary",
                        icon=":material/check:",
                        on_click=_on_import_paste,
                    )

    if raw is None:
        st.warning("尚未加载到可用的评论数据，请重新上传文件或使用示例数据。")
        return

    # ---- 字段映射：自动识别并折叠为摘要；仅缺必填 / 手动调整时才展开 ----
    options = [NO_COLUMN] + columns
    guesses = guess_mapping(columns)
    norm_guess: dict[str, str | None] = {}
    for field in CANONICAL_FIELDS:
        fk = field["key"]
        guessed = guesses.get(fk, NO_COLUMN)
        guessed = guessed if guessed in options else NO_COLUMN
        norm_guess[fk] = None if guessed == NO_COLUMN else str(guessed)
        key = f"map_{scenario_key}_{fk}"
        if key not in st.session_state or st.session_state[key] not in options:
            st.session_state[key] = guessed
    mapping: dict[str, str | None] = {}
    for field in CANONICAL_FIELDS:
        fk = field["key"]
        chosen = st.session_state.get(f"map_{scenario_key}_{fk}")
        mapping[fk] = None if chosen in (None, NO_COLUMN) else str(chosen)

    mapped_count = sum(1 for value in mapping.values() if value)
    edited = any(mapping.get(f["key"]) != norm_guess.get(f["key"]) for f in CANONICAL_FIELDS)
    missing_content = mapping.get("content") is None
    total_fields = len(CANONICAL_FIELDS)
    if missing_content:
        map_tone, map_badge = "err", "缺少必填「评论内容」"
    elif edited:
        map_tone, map_badge = "edit", f"已手动调整 · 已匹配 {mapped_count} / {total_fields}"
    elif mapped_count == total_fields:
        map_tone, map_badge = "ok", f"已自动匹配 {mapped_count} / {total_fields}"
    else:
        map_tone, map_badge = "plain", f"已匹配 {mapped_count} / {total_fields}（其余可留空）"
    map_items = [
        {"label": f["label"], "required": f["required"], "column": mapping.get(f["key"])}
        for f in CANONICAL_FIELDS
    ]

    clean_df = None
    report: dict | None = None
    clean_html = ""
    clean_expand = False
    clean_error = ""
    if not missing_content:
        try:
            clean_df, report = clean_reviews(raw, mapping)
            st.session_state.clean_df = clean_df
            st.session_state.clean_report = report
            clean_html, clean_expand = ui.import_clean_summary_html(report)
        except CleaningError as err:
            clean_error = str(err)
            st.session_state.clean_df = None
            st.session_state.clean_report = None
    else:
        st.session_state.clean_df = None
        st.session_state.clean_report = None

    with st.container(key="import_check_card"):
        st.markdown(ui.import_mapping_summary_html(map_items, badge=map_badge, tone=map_tone), unsafe_allow_html=True)
        with st.expander("调整字段映射", expanded=bool(missing_content), icon=":material/tune:"):
            map_cols = st.columns(len(CANONICAL_FIELDS))
            for i, field in enumerate(CANONICAL_FIELDS):
                fk = field["key"]
                label = field["label"] + (" *" if field["required"] else "")
                with map_cols[i]:
                    st.selectbox(label, options, key=f"map_{scenario_key}_{fk}")
            st.caption("原始数据预览（前 5 行）")
            st.dataframe(raw.head(5), width="stretch", hide_index=True)

        if missing_content:
            st.markdown(
                '<div class="rl-check-note">请先展开上方「调整字段映射」，为「评论内容」选择对应的列后才能清洗并分析。</div>',
                unsafe_allow_html=True,
            )
        elif clean_error:
            st.error(clean_error)
        elif report is not None and clean_df is not None:
            st.markdown('<div class="rl-check-sep"></div>', unsafe_allow_html=True)
            st.markdown(clean_html, unsafe_allow_html=True)
            with st.expander("查看清洗明细与预览", expanded=bool(clean_expand), icon=":material/fact_check:"):
                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("原始条数", report["raw_rows"])
                m2.metric("有效条数", report["kept"])
                m3.metric("过滤条数", report["dropped_total"])
                m4.metric("去重删除", report["dropped_duplicate"])
                m5.metric("保留率", f"{report['keep_rate']:.1f}%")
                st.dataframe(pd.DataFrame(report_steps(report)), hide_index=True, width="stretch")
                notes: list[str] = []
                if report["has_date"]:
                    notes.append(
                        f"时间范围：{report['date_min']} ~ {report['date_max']}；时间无法解析 {report['bad_dates']} 条"
                    )
                else:
                    notes.append("未识别到可用的评论时间，后续将隐藏趋势图，环比与异常检测也会跳过")
                if report["bad_ratings"]:
                    notes.append(f"评分越界（非 1–5）{report['bad_ratings']} 条，已置空")
                if not report["has_rating"]:
                    notes.append("未识别到可用评分（可选字段，不影响分析）")
                st.caption("；".join(notes) + "。")
                st.caption("清洗后预览（前 20 条，已做 HTML/URL 清理与手机号/邮箱打码）")
                st.dataframe(clean_df.head(20), width="stretch", hide_index=True, height=240)

    # 低频配置：固定标签体系查看与下载（默认折叠）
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

    # ---- 吸底操作条：唯一主操作，始终留在视口底部 ----
    ready = clean_df is not None and len(clean_df) > 0
    n_show = int(len(clean_df)) if clean_df is not None else rows_raw
    pending = bool(source in ("upload", "paste") and st.session_state.get("result_payload") is None)
    dock_label = "待分析数据" if pending else "当前数据"
    dock_value = f"{current_src_cn} · {n_show} 条"
    hint = ""
    if not ready:
        hint = "请先补全必填字段「评论内容」" if missing_content else "清洗未通过，请检查上方提示"
    if llm["configured"]:
        run_note = f"大模型 `{llm['model']}` 逐批抽取（每批 {batch_size()} 条），完成后自动切换到看板"
    else:
        run_note = "规则降级引擎即时完成（未配置 LLM_API_KEY，会明确标注），完成后自动切换到看板"

    with st.container(key="import_dock"):
        d1, d2 = st.columns([4.7, 3.5], vertical_alignment="center")
        with d1:
            st.markdown(ui.import_dock_summary_html(label=dock_label, value=dock_value, hint=hint), unsafe_allow_html=True)
        with d2:
            with st.container(
                horizontal=True,
                horizontal_alignment="right",
                vertical_alignment="center",
                gap="small",
                key="import_dock_actions",
            ):
                if pending:
                    st.button(
                        "取消",
                        key="import_cancel",
                        on_click=_on_cancel_import,
                        help="丢弃这份待分析数据，回到示例数据看板",
                    )
                clicked = st.button(
                    f"开始分析（{n_show} 条）",
                    type="primary",
                    key="import_run_btn",
                    icon=":material/play_arrow:",
                    disabled=not ready,
                    help=f"按当前字段映射与清洗结果开始分析（{run_note}）" if ready else "请先补全字段映射或检查清洗错误",
                )
        if clicked:
            _run_analysis_clicked()


# ---------------------------------------------------------------------------
# 功能区 3：溯源质检
# ---------------------------------------------------------------------------
def render_quality_tab() -> None:
    analysis = _get_analysis()
    if analysis is None:
        st.info("暂无分析结果。请先到「数据导入」完成分析。")
        return
    base_payload = st.session_state.get("result_payload") or {}
    payload = _effective_payload() or base_payload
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

    # ---- 1.5) 人工校准（修正 AI 误判 → 全局重算 + 反馈样本） ----
    st.divider()
    st.subheader("人工校准（修正 AI 误判，联动全局重算）")
    run_id = str(analysis["meta"].get("run_id", ""))
    calibrations = _storage().get_calibrations(run_id)
    base_reviews = list(base_payload.get("reviews", []) or [])
    base_aspects: dict[str, list[dict]] = defaultdict(list)
    for a in base_payload.get("aspects", []) or []:
        base_aspects[str(a.get("review_id"))].append(a)
    base_by_id = {str(r.get("review_id")): r for r in base_reviews}
    calibrated_n = len(calibrations)
    st.caption(
        "修改单条评论的情感或主题后立即全局重算（KPI / 图表 / 摘要 / 原文依据同步）；"
        "校准记录持久化到 SQLite，并可导出 JSONL 作为 Few-Shot 反馈样本或提示词回归用例。"
    )
    if calibrated_n:
        latest = max(str(c.get("updated_at", "")) for c in calibrations.values()).replace("T", " ")[:19]
        st.markdown(f"已校准 **{calibrated_n}** 条 · 最近更新 `{latest}`")
    calib_scope = st.radio("校准范围", ["低置信度", "全部评论", "已校准"], horizontal=True, key="calib_scope")

    def _conf(rev: dict) -> float:
        try:
            return float(rev.get("confidence", 1.0) or 0)
        except (TypeError, ValueError):
            return 0.0

    if calib_scope == "低置信度":
        pool_rows = sorted(
            [r for r in base_reviews if _conf(r) < LOW_CONFIDENCE_THRESHOLD],
            key=lambda r: (_conf(r), str(r.get("review_id"))),
        )
    elif calib_scope == "已校准":
        pool_rows = [base_by_id[rid] for rid in calibrations if rid in base_by_id]
    else:
        pool_rows = sorted(base_reviews, key=lambda r: (_conf(r), str(r.get("review_id"))))
    if not pool_rows:
        st.caption("该范围内没有可校准的评论。")
    else:
        pool_ids = [str(r.get("review_id")) for r in pool_rows]
        if st.session_state.get("calib_review_id") not in pool_ids:
            st.session_state["calib_review_id"] = pool_ids[0]

        def _fmt_rid(rid: str) -> str:
            r = base_by_id.get(rid, {})
            topics_txt = "；".join(
                dict.fromkeys(str(a.get("aspect")) for a in base_aspects.get(rid, []) if a.get("aspect"))
            ) or "无"
            tag = " · 已校准" if rid in calibrations else ""
            return (
                f"{rid} · 置信度 {_conf(r):.2f} · {SENT_CN.get(str(r.get('overall_sentiment', 'neutral')), '中性')}"
                f" · {topics_txt}{tag}"
            )

        rid = st.selectbox("选择评论", pool_ids, format_func=_fmt_rid, key="calib_review_id")
        base_rev = base_by_id.get(rid, {})
        current_cal = calibrations.get(rid) or {}
        cur_senti_key = current_cal.get("sentiment") or str(base_rev.get("overall_sentiment", "neutral"))
        cur_senti_cn = SENT_CN.get(cur_senti_key, "中性")
        if cur_senti_cn not in ("正向", "中性", "负向"):
            cur_senti_cn = "中性"
        ai_topics = list(
            dict.fromkeys(str(a.get("aspect")) for a in base_aspects.get(rid, []) if a.get("aspect"))
        )
        cur_topics = list(current_cal["topics"]) if current_cal.get("topics") is not None else ai_topics
        all_tags = [t["name"] for t in taxonomy_tags(st.session_state.scenario_key)]
        cl, cr = st.columns([1.25, 1.0], gap="large")
        with cl:
            st.markdown(
                f"**{rid}** · {base_rev.get('date', '') or '无日期'} · AI 原判："
                f"{SENT_CN.get(str(base_rev.get('overall_sentiment', 'neutral')), '中性')} / "
                f"{'；'.join(ai_topics) or '无明确主题'}"
            )
            st.markdown(
                f"<div class='rl-calib-quote'>{ui.esc(str(base_rev.get('content', '')))}</div>",
                unsafe_allow_html=True,
            )
        with cr:
            ver = int(st.session_state.get("calib_ver", 0))
            senti_cn = st.radio(
                "人工判定情感",
                ["正向", "中性", "负向"],
                index=["正向", "中性", "负向"].index(cur_senti_cn),
                horizontal=True,
                key=f"calib_sent_{rid}_{ver}",
            )
            chosen_topics = st.multiselect(
                "人工判定主题（可多选；留空 = 无明确主题）",
                options=all_tags,
                default=[t for t in cur_topics if t in all_tags],
                key=f"calib_topics_{rid}_{ver}",
                help="从固定标签体系中选；取消勾选即表示该评论不提及此主题。",
            )
            b1, b2 = st.columns(2)
            with b1:
                save_click = st.button(
                    "保存校准", type="primary", key=f"calib_save_{rid}", width="stretch", icon=":material/save:"
                )
            with b2:
                revoke_click = st.button(
                    "撤销校准",
                    key=f"calib_reset_{rid}",
                    width="stretch",
                    icon=":material/undo:",
                    disabled=rid not in calibrations,
                )
            if rid in calibrations:
                cal_ts = str(current_cal.get("updated_at", "")).replace("T", " ")[:19]
                st.caption(f"已人工校准 · {cal_ts} · 再次保存将覆盖")
            if save_click:
                new_key = CN_TO_KEY.get(senti_cn, "neutral")
                cleaned_topics = [t for t in chosen_topics if t in all_tags]
                _storage().set_calibration(run_id, rid, new_key, cleaned_topics)
                _reset_outputs()
                st.session_state["calib_ver"] = ver + 1
                st.toast(f"已保存 {rid} 的人工校准，看板将按校正结果重算")
                st.rerun()
            if revoke_click:
                _storage().delete_calibration(run_id, rid)
                _reset_outputs()
                st.session_state["calib_ver"] = ver + 1
                st.toast(f"已撤销 {rid} 的人工校准")
                st.rerun()
    if calibrations:
        ex_l, ex_r = st.columns([1.15, 2.85], vertical_alignment="center")
        with ex_l:
            st.download_button(
                "导出校准样本 JSONL",
                data=calibration_jsonl(base_payload, calibrations),
                file_name=f"calibration_samples_{run_id}.jsonl",
                mime="application/x-ndjson",
                key="dl_calib_jsonl",
                width="stretch",
                icon=":material/download:",
                help="每条样本含原文、AI 原始判定与人工判定；可用于 Few-Shot 示例或提示词回归测试集",
            )
        with ex_r:
            st.caption(
                f"共 {calibrated_n} 条样本；JSONL 每行一条（review_id / content / ai / human），可留作持续优化提示词与标签口径的反馈数据。"
            )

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
        st.info("暂无分析结果。请先到「数据导入」完成分析。")
        return
    payload = _effective_payload() or {}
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
_current_payload = _effective_payload()
render_header(_current_analysis, _current_payload)
page = render_nav()

if page == NAV_DASH:
    with st.container(key="page_dash"):
        render_dashboard()
elif page == NAV_DATA:
    with st.container(key="page_data"):
        render_data_tab()
elif page == NAV_QUALITY:
    with st.container(key="page_quality"):
        render_quality_tab()
else:
    with st.container(key="page_actions"):
        render_actions_tab()
