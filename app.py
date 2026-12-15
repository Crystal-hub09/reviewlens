"""ReviewLens · 口碑透镜 — Streamlit 入口（Day 1 骨架）。

页面结构：顶栏（场景/数据来源/运行模式） + 左侧栏（参数） + 4 个 Tab。
当前已完成：数据导入、字段映射、清洗与清洗报告、标签体系展示、看板占位。
后续（Day 2–4）：批量抽取、看板、溯源质检、AI 行动中心。
"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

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
    get_llm_config,
    load_scenario_config,
    load_taxonomy,
    taxonomy_tags,
)

st.set_page_config(
    page_title="ReviewLens · 口碑透镜",
    layout="wide",
    initial_sidebar_state="expanded",
)

SCENARIO_CFG = load_scenario_config()
SCENARIOS: dict = SCENARIO_CFG["scenarios"]
DEFAULT_SCENARIO: str = SCENARIO_CFG["default_scenario"]
CANONICAL_FIELDS: list[dict] = SCENARIO_CFG["canonical_fields"]
TAXONOMY = load_taxonomy()

SENTIMENT_THREE = "三分类（正向 / 中性 / 负向）"
SENTIMENT_TWO = "二分类（好评 / 差评）"


# ---------------------------------------------------------------------------
# 状态管理
# ---------------------------------------------------------------------------
def _clear_mapping_keys() -> None:
    for key in [k for k in st.session_state.keys() if str(k).startswith("map_")]:
        del st.session_state[key]


def _reset_for(scenario_key: str) -> None:
    """切场景 / 重新加载示例：载入示例数据并清空分析结果与字段映射。"""
    st.session_state.scenario_key = scenario_key
    st.session_state.source = "demo"
    st.session_state.raw_df = load_demo_reviews(scenario_key)
    st.session_state.clean_df = None
    st.session_state.clean_report = None
    st.session_state.upload_sig = None
    st.session_state.uploader_version = st.session_state.get("uploader_version", 0) + 1
    _clear_mapping_keys()
    # 示例数据列名与规范字段一致，直接预置映射
    for field in CANONICAL_FIELDS:
        st.session_state[f"map_{scenario_key}_{field['key']}"] = field["key"]


def _on_scenario_change() -> None:
    _reset_for(st.session_state.scenario_key)


def _on_reload_demo() -> None:
    _reset_for(st.session_state.scenario_key)


if "scenario_key" not in st.session_state:
    st.session_state.sentiment_mode = SENTIMENT_THREE
    st.session_state.top_n = 10
    _reset_for(DEFAULT_SCENARIO)


# ---------------------------------------------------------------------------
# 左侧栏
# ---------------------------------------------------------------------------
def render_sidebar() -> None:
    llm = get_llm_config()
    with st.sidebar:
        st.subheader("分析参数配置")
        st.radio(
            "情感分类粒度",
            [SENTIMENT_THREE, SENTIMENT_TWO],
            key="sentiment_mode",
            help="二分类口径：好评 = 正向 + 中性，差评 = 负向。",
        )
        st.caption("二分类口径：好评 = 正向 + 中性，差评 = 负向。")
        st.selectbox(
            "主题展示数量",
            [5, 10, 20],
            key="top_n",
            help="只影响图表展示截断，不重跑 LLM；完整统计始终按固定标签枚举计算。",
        )
        st.caption("参数修改后，点击「开始分析」生效。")

        st.divider()
        with st.expander("口径说明", expanded=False):
            st.markdown(
                "- **有效评论数**：成功完成抽取的评论条数。\n"
                "- **好评率**：正向条数 / 有效评论数（中性不计入分子）。\n"
                "- **主题提及数**：提及该主题的去重评论条数，同一评论多次提及算 1 条。\n"
                "- **提效倍数**：人工预估耗时（每条 30 秒）/ 工具实际耗时。\n"
                "- **一致率**：AI 结果与人工标注一致的条数 / 已标注条数。"
            )

        st.divider()
        mode = f"LLM 已配置：`{llm['model']}`" if llm["configured"] else "未配置 Key：将使用规则降级模式"
        st.caption(f"运行模式：{mode}")
        st.caption(f"Prompt 版本：{PROMPT_VERSION}")


# ---------------------------------------------------------------------------
# 顶栏
# ---------------------------------------------------------------------------
def render_header() -> None:
    llm = get_llm_config()
    st.title("ReviewLens · 口碑透镜")
    st.caption("AI 用户口碑评论洞察工作台 —— 每条结论都能追到原文，每一步 AI 输出都能被校验。")

    col_scene, col_source, col_mode = st.columns([1.2, 1.6, 1.2], vertical_alignment="bottom")
    with col_scene:
        st.selectbox(
            "场景预设",
            list(SCENARIOS.keys()),
            format_func=lambda k: SCENARIOS[k]["name"],
            key="scenario_key",
            on_change=_on_scenario_change,
        )
    with col_source:
        source_text = "示例数据（合成）" if st.session_state.source == "demo" else "上传数据"
        st.markdown(
            f"**数据来源**<br>`{source_text}` · 原始 {len(st.session_state.raw_df)} 条",
            unsafe_allow_html=True,
        )
    with col_mode:
        mode_text = f"LLM：{llm['model']}" if llm["configured"] else "未配置 Key（规则降级）"
        st.markdown(f"**运行模式**<br>`{mode_text}`", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Tab 1 核心看板（占位，Day 2–3 接入）
# ---------------------------------------------------------------------------
def render_dashboard() -> None:
    scenario_key = st.session_state.scenario_key
    raw = st.session_state.raw_df
    st.info(
        "核心看板将在 Day 2–3 接入：预计算示例首屏、KPI、四张图、观点摘要表与原文下钻。"
        "当前已完成数据层，可先在「数据与标签」查看清洗与标签体系。"
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("当前场景", SCENARIOS[scenario_key]["name"])
    c2.metric("原始评论条数", len(raw))
    c3.metric("标签体系规模", f"{len(taxonomy_tags(scenario_key))} 个标签")
    c4.metric("数据来源", "示例数据" if st.session_state.source == "demo" else "用户上传")


# ---------------------------------------------------------------------------
# Tab 2 数据与标签
# ---------------------------------------------------------------------------
def render_data_tab() -> None:
    scenario_key = st.session_state.scenario_key

    st.subheader("数据导入")
    st.caption("支持 CSV（UTF-8 / GB18030，≤ 10MB）；内置示例为合成数据，仅用于演示。")

    up_col, btn_col = st.columns([3, 1], vertical_alignment="bottom")
    with up_col:
        uploaded = st.file_uploader(
            "上传评论 CSV",
            type=["csv"],
            label_visibility="collapsed",
            key=f"uploader_v{st.session_state.get('uploader_version', 0)}",
        )
    with btn_col:
        st.button("重新加载示例数据", width="stretch", on_click=_on_reload_demo)

    # 新上传文件：解析并替换当前数据，等待用户映射字段
    if uploaded is not None:
        sig = f"{uploaded.name}:{uploaded.size}"
        if st.session_state.get("upload_sig") != sig:
            try:
                df = read_csv_bytes(uploaded.getvalue())
                st.session_state.raw_df = df
                st.session_state.source = "upload"
                st.session_state.upload_sig = sig
                st.session_state.clean_df = None
                st.session_state.clean_report = None
                _clear_mapping_keys()
                st.rerun()
            except CleaningError as err:
                st.error(str(err))

    raw = st.session_state.raw_df
    columns = list(raw.columns)
    options = [NO_COLUMN] + [str(c) for c in columns]

    st.markdown("**字段映射**（带 * 为必填；每列只能选一次，未用到的选「不使用」）")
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

    # 清洗（本地确定性计算，数据量不大时每次刷新重算即可）
    if mapping.get("content") is None:
        st.warning("请先选择「评论内容」对应的列（必填），才能继续清洗。")
        st.session_state.clean_df = None
        st.session_state.clean_report = None
    else:
        try:
            clean_df, report = clean_reviews(raw, mapping)
            st.session_state.clean_df = clean_df
            st.session_state.clean_report = report
        except CleaningError as err:
            st.error(str(err))
            st.session_state.clean_df = None
            st.session_state.clean_report = None

    report = st.session_state.get("clean_report")
    clean_df = st.session_state.get("clean_df")

    st.divider()
    st.subheader("清洗报告")
    if report is None or clean_df is None:
        st.caption("完成字段映射后，这里会显示清洗结果。")
        return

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
        notes.append("未识别到可用的评论时间，后续将隐藏趋势图、环比与异常检测")
    if report["bad_ratings"]:
        notes.append(f"评分越界（非 1–5）{report['bad_ratings']} 条，已置空")
    if not report["has_rating"]:
        notes.append("未识别到可用评分（可选字段，不影响分析）")
    st.caption("；".join(notes) + "。")

    st.markdown("**清洗后预览**（前 20 条）")
    st.dataframe(clean_df.head(20), width="stretch", hide_index=True, height=280)

    st.divider()
    left, right = st.columns([1, 2], vertical_alignment="center")
    with left:
        clicked = st.button("开始分析", type="primary", width="stretch")
    with right:
        st.caption("Day 1 已完成数据层；批量抽取（进度、失败重试、降级）与看板将在 Day 2–3 接入。")
    if clicked:
        st.info("分析管线尚未接入（Day 2）：当前可用的是示例数据、字段映射与清洗报告。")

    with st.expander("查看当前场景的标签体系（固定枚举，保证统计口径稳定）", expanded=False):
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
# Tab 3 / Tab 4 占位（Day 4 接入）
# ---------------------------------------------------------------------------
def render_quality_tab() -> None:
    st.subheader("溯源与质量校验")
    st.info(
        "将在 Day 4 接入：按主题 / 情感 / 低置信度筛选原评，展示人工标注一致率、混淆矩阵，"
        "并支持现场抽标 20 条（ai 结果 vs 人工标注对比）。"
    )


def render_actions_tab() -> None:
    st.subheader("AI 行动中心")
    st.info(
        "将在 Day 4 接入：一键生成口碑周报、带优先级的改进任务清单、"
        "客服回复 / 产品需求 / 用户安抚文案，以及合并导出 Markdown 报告。"
    )


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
render_sidebar()
render_header()

tab_dashboard, tab_data, tab_quality, tab_actions = st.tabs(
    ["核心看板", "数据与标签", "溯源质检", "AI 行动中心"]
)
with tab_dashboard:
    render_dashboard()
with tab_data:
    render_data_tab()
with tab_quality:
    render_quality_tab()
with tab_actions:
    render_actions_tab()
