"""导出：分析结果 CSV、任务清单 CSV、完整 Markdown 报告。

所有 Markdown 数字直接取自 analytics / evaluation 的确定性结果；
附录固定写明数据来源、样本量、清洗与失败统计、模型与 Prompt 版本、已知局限。
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

import pandas as pd

from analytics import format_seconds
from config import PROMPT_VERSION, load_scenario_config
from decision import prioritize_pains

SENT_CN = {"positive": "正向", "neutral": "中性", "negative": "负向"}
SOURCE_CN = {"demo": "内置示例数据（合成，仅用于演示）", "upload": "用户上传数据"}


def _executive_summary(analysis: dict, payload: dict, scenario_name: str) -> list[str]:
    """报告首屏「执行摘要」：3 段说清样本口径、结构发现、首要行动（数字全部来自确定性统计）。"""
    k = analysis["kpis"]
    senti = analysis["sentiment"]
    meta = payload.get("meta", {}) or {}
    scenario_key = str(meta.get("scenario", "movie"))

    labels = [str(x) for x in (senti.get("labels") or [])]
    counts = list(senti.get("counts") or [])
    pcts = list(senti.get("pcts") or [])
    senti_text = "、".join(f"{lab} {pct}%（{cnt} 条）" for lab, cnt, pct in zip(labels, counts, pcts))
    neg_idx = labels.index("负向") if "负向" in labels else (labels.index("差评") if "差评" in labels else None)
    neg_pct = pcts[neg_idx] if neg_idx is not None and neg_idx < len(pcts) else 0
    neg_cnt = counts[neg_idx] if neg_idx is not None and neg_idx < len(counts) else 0
    rate_note = "二分类：好评 = 正向 + 中性" if k.get("mode") == "two" else "三分类：正向 / 有效评论数"

    lines: list[str] = ["## 执行摘要", ""]
    lines.append(
        f"本次对 **{scenario_name}** 的 **{k['n_valid']}** 条有效评论（原始 {k['n_raw']} 条，失败跳过 {k['n_skipped']} 条）"
        f"完成情感与主题抽取：整体好评率 **{k['good_rate']}%**（{k['good_count']}/{k['n_valid']}，{rate_note}），"
        f"负向占 **{neg_pct}%**（{neg_cnt}/{k['n_valid']} 条）；情感分布为 {senti_text}。"
    )
    lines.append("")

    top_theme = k.get("top_theme")
    top_pain = k.get("top_pain")
    if top_theme and top_pain:
        same = str(top_theme["topic"]) == str(top_pain["topic"])
        if same:
            lines.append(
                f"主题层面，**{top_theme['topic']}** 既是提及最多的主题（{top_theme['mentions']} 条），"
                f"也是负面最集中的主题（负面 {top_pain['negative']} 条，负面提及率 {top_pain['neg_rate']}% "
                f"= {top_pain['negative']}/{top_pain['mentions']}）—— 高频与风险同源。"
            )
        else:
            lines.append(
                f"主题层面，提及最多的是 **{top_theme['topic']}**（{top_theme['mentions']} 条）；"
                f"负面最集中的是 **{top_pain['topic']}**（负面 {top_pain['negative']} 条，"
                f"负面提及率 {top_pain['neg_rate']}% = {top_pain['negative']}/{top_pain['mentions']}）。"
            )
        lines.append("")

    pri = prioritize_pains(analysis, payload, scenario_key, limit=1)
    if pri:
        top = pri[0]
        lines.append(
            f"**首要行动**：优先处理 **{top['topic']}**（{top['tier']}，优先级分 {top['priority_score']}）——{top['action']}"
        )
        lines.append("")
    return lines


def _to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")


def reviews_dataframe(payload: dict) -> pd.DataFrame:
    """评论级明细表（中文列名，便于直接打开）。"""
    aspects_by_review: dict[str, list[dict]] = {}
    for a in payload.get("aspects", []):
        aspects_by_review.setdefault(str(a.get("review_id")), []).append(a)
    rows = []
    for r in payload.get("reviews", []):
        rid = str(r.get("review_id"))
        asp = aspects_by_review.get(rid, [])
        rows.append(
            {
                "评论ID": rid,
                "日期": r.get("date", ""),
                "原文": r.get("content", ""),
                "评分": r.get("rating"),
                "点赞数": r.get("likes", 0),
                "AI情感": SENT_CN.get(str(r.get("overall_sentiment")), str(r.get("overall_sentiment"))),
                "置信度": r.get("confidence"),
                "摘要": r.get("summary", ""),
                "主题": "；".join(str(a.get("aspect")) for a in asp),
                "证据片段": "；".join(str(a.get("evidence", "")) for a in asp if a.get("evidence")),
            }
        )
    return pd.DataFrame(rows)


def aspects_dataframe(payload: dict) -> pd.DataFrame:
    """方面级明细表。"""
    return pd.DataFrame(
        [
            {
                "评论ID": a.get("review_id"),
                "主题": a.get("aspect"),
                "方面情感": SENT_CN.get(str(a.get("sentiment")), str(a.get("sentiment"))),
                "证据片段": a.get("evidence", ""),
                "置信度": a.get("confidence"),
                "紧急度": a.get("urgency", "low"),
            }
            for a in payload.get("aspects", [])
        ]
    )


def failed_dataframe(payload: dict) -> pd.DataFrame:
    return pd.DataFrame(
        [{"评论ID": f.get("review_id"), "失败原因": f.get("reason")} for f in payload.get("failed", [])]
    )


def tasks_dataframe(tasks: list[dict]) -> pd.DataFrame:
    """任务清单：用于页面表格与 CSV 导出。"""
    return pd.DataFrame(
        [
            {
                "优先级": t["priority"],
                "问题主题": t["topic"],
                "负面提及数": t["negative"],
                "负面提及率(%)": t["neg_rate"],
                "优先级分": t["priority_score"],
                "建议动作": t["action"],
                "状态": t.get("status_cn") or {"todo": "待处理", "doing": "进行中", "done": "已完成"}.get(t.get("status", "todo"), "待处理"),
                "原文依据": "；".join(f"{x['comment_id']}『{x['quote']}』" for x in t.get("evidence_detail", [])),
            }
            for t in tasks
        ]
    )


def reviews_csv_bytes(payload: dict) -> bytes:
    return _to_csv_bytes(reviews_dataframe(payload))


def aspects_csv_bytes(payload: dict) -> bytes:
    return _to_csv_bytes(aspects_dataframe(payload))


def tasks_csv_bytes(tasks: list[dict]) -> bytes:
    return _to_csv_bytes(tasks_dataframe(tasks))

def excel_bytes(df: pd.DataFrame, notes: dict[str, object] | None = None) -> bytes:
    """评论级明细导出为 .xlsx（openpyxl）：筛选结果 + 筛选说明两个工作表。"""
    bio = BytesIO()
    with pd.ExcelWriter(bio, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="筛选结果")
        ws = writer.sheets["筛选结果"]
        for i, col in enumerate(df.columns, start=1):
            values = [str(v) for v in df.iloc[:, i - 1].head(200).tolist()] if len(df) else []
            width = max([len(str(col))] + [len(v) for v in values]) + 2
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(width, 8), 60)
        if notes:
            notes_df = pd.DataFrame([{"字段": k, "值": v} for k, v in notes.items()])
            notes_df.to_excel(writer, index=False, sheet_name="筛选说明")
            ws2 = writer.sheets["筛选说明"]
            ws2.column_dimensions["A"].width = 16
            ws2.column_dimensions["B"].width = 56
    return bio.getvalue()


# ---------------------------------------------------------------------------
# Markdown 完整报告
# ---------------------------------------------------------------------------
def _md_table(headers: list[str], rows: list[list[object]]) -> str:
    def cell(v: object) -> str:
        return str(v).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(cell(v) for v in row) + " |")
    return "\n".join(lines)


def build_markdown_report(
    *,
    analysis: dict,
    payload: dict,
    weekly_report: dict | None = None,
    tasks: list[dict] | None = None,
    action_results: dict[str, dict] | None = None,
    golden_eval: dict | None = None,
    live_eval: dict | None = None,
    period_compare: dict | None = None,
) -> str:
    """合并「看板核心结论 + 周报 + 任务清单 + 话术 + 质检 + 数据附录」为 Markdown。"""
    meta = payload.get("meta", {}) or {}
    k = analysis["kpis"]
    sentiment = analysis["sentiment"]
    q = analysis["qoq"]
    trend = analysis["trend"]
    scenario_key = str(meta.get("scenario", "movie"))
    scenario_name = load_scenario_config()["scenarios"].get(scenario_key, {}).get("name", scenario_key)
    mode_text = "大模型抽取（LLM）" if meta.get("mode") == "llm" else "规则降级模式（未调用大模型）"

    lines: list[str] = []
    lines.append(f"# {scenario_name} · 口碑洞察报告")
    lines.append("")
    lines.append(
        f"> 生成时间：{datetime.now():%Y-%m-%d %H:%M} ｜ 分析模式：{mode_text} ｜ 模型：`{meta.get('model', '-')}` ｜ Prompt 版本：`{meta.get('prompt_version', PROMPT_VERSION)}`"
    )
    lines.append("")

    # ---- 执行摘要（报告首屏：样本口径 → 结构发现 → 首要行动） ----
    lines.extend(_executive_summary(analysis, payload, scenario_name))

    # ---- 一、核心结论 ----
    lines.append("## 一、核心结论")
    lines.append("")
    lines.append(f"- **有效评论数**：{k['n_valid']} 条（原始 {k['n_raw']} 条，失败跳过 {k['n_skipped']} 条）。")
    rate_note = "（二分类口径：好评 = 正向 + 中性）" if k["mode"] == "two" else "（三分类口径：正向 / 有效评论数）"
    lines.append(f"- **整体好评率**：{k['good_rate']}%（{k['good_count']} / {k['n_valid']}）{rate_note}。")
    top_theme = k.get("top_theme")
    if top_theme:
        lines.append(f"- **高频核心主题 TOP1**：{top_theme['topic']}（提及 {top_theme['mentions']}/{k['n_valid']} 条，占有效评论 {top_theme['mentions'] / max(k['n_valid'], 1) * 100:.1f}%）。")
    top_pain = k.get("top_pain")
    if top_pain:
        lines.append(
            f"- **最高发负面痛点**：{top_pain['topic']}（负面 {top_pain['negative']}/{top_pain['mentions']} 条，负面提及率 {top_pain['neg_rate']}%，优先级分 {top_pain['priority_score']}）。"
        )
    if q.get("available"):
        lines.append(
            f"- **环比**：负面率 {q['neg_before']}% → {q['neg_after']}%（{q['neg_delta_pp']:+.1f}pp）；"
            f"好评率 {q['good_before']}% → {q['good_after']}%（{q['good_delta_pp']:+.1f}pp）（前后各 {q['n_before']} / {q['n_after']} 条）。"
        )
    else:
        lines.append(f"- **环比**：未计算（{q.get('reason', '样本不足')}）。")
    if period_compare and period_compare.get("available"):
        lines.append(f"- **周期对比**：{period_compare.get('verdict_text', '')}")
    lines.append(f"- **异常预警**：{trend.get('anomaly_note', '未检测到显著异常')}。")
    eff = k["efficiency"]
    lines.append(
        f"- **效率对比**：本次分析 {eff['n']} 条，工具耗时 {format_seconds(eff['actual_seconds'])}，"
        f"人工预估 {format_seconds(eff['manual_seconds'])}（按每条 {eff['per_review_seconds']} 秒估算），提效 {eff['multiple']:,.1f} 倍。"
    )
    lines.append("")

    # ---- 二、情感分布 ----
    lines.append("## 二、情感分布")
    lines.append("")
    lines.append(
        _md_table(
            ["类别", "条数", "占比"],
            [[label, int(c), f"{p}%"] for label, c, p in zip(sentiment["labels"], sentiment["counts"], sentiment["pcts"])],
        )
    )
    lines.append("")

    # ---- 三、高频主题排行 ----
    lines.append(f"## 三、高频主题排行（展示 TOP {analysis['params']['top_n']}，共 {len(analysis['themes'])} 个被提及）")
    lines.append("")
    if analysis["themes_top"]:
        lines.append(
            _md_table(
                ["主题", "分组", "提及数", "正向", "中性", "负向", "负面率(%)", "优先级分", "核心观点摘要"],
                [
                    [
                        t["topic"], t["group"], t["mentions"], t["positive"], t["neutral"], t["negative"],
                        t["neg_rate"], t["priority_score"], t["summary"],
                    ]
                    for t in analysis["themes_top"]
                ],
            )
        )
    else:
        lines.append("（未识别到明确主题）")
    lines.append("")

    # ---- 四、负面痛点排行 ----
    lines.append("## 四、负面痛点排行（TOP 8，按负面条数降序）")
    lines.append("")
    if analysis["pains_top"]:
        lines.append(
            _md_table(
                ["排名", "主题", "负面条数", "提及数", "负面率(%)", "最高紧急度", "优先级分"],
                [
                    [i, t["topic"], t["negative"], t["mentions"], t["neg_rate"], t["top_urgency"] or "-", t["priority_score"]]
                    for i, t in enumerate(analysis["pains_top"], start=1)
                ],
            )
        )
    else:
        lines.append("（未识别到负面痛点）")
    lines.append("")

    # ---- 五、周报 ----
    if weekly_report and weekly_report.get("text"):
        lines.append("## 五、AI 口碑周报")
        lines.append("")
        src = {"llm": f"大模型生成（{weekly_report.get('model', '-')}）", "rule": "规则模板生成（未配置 LLM Key）"}.get(
            weekly_report.get("source", "rule"), "规则模板生成（LLM 输出未通过校验）"
        )
        lines.append(f"*生成方式：{src}；数字均由统计模块预先计算，文案只做表述。*")
        lines.append("")
        lines.append(weekly_report["text"])
        lines.append("")

    # ---- 六、任务清单 ----
    if tasks:
        lines.append("## 六、改进任务清单（按优先级分降序）")
        lines.append("")
        lines.append(
            _md_table(
                ["优先级", "问题主题", "负面提及数", "优先级分", "建议动作", "状态", "原文依据"],
                [
                    [
                        t["priority"], t["topic"], t["negative"], t["priority_score"], t["action"],
                        t.get("status_cn", "待处理"),
                        "；".join(f"{x['comment_id']}『{x['quote']}』" for x in t.get("evidence_detail", [])),
                    ]
                    for t in tasks
                ],
            )
        )
        lines.append("")

    # ---- 七、痛点文案 ----
    if action_results:
        lines.append("## 七、痛点应对话术与需求描述")
        lines.append("")
        for (topic, action_type), res in action_results.items():
            label = res.get("label", action_type)
            src = "大模型生成" if res.get("source") == "llm" else "规则模板生成"
            lines.append(f"### {topic} · {label}（{src}）")
            lines.append("")
            lines.append(res.get("text", ""))
            lines.append("")

    # ---- 八、质量校验 ----
    lines.append("## 八、质量校验")
    lines.append("")
    if golden_eval and golden_eval.get("available"):
        lines.append(
            f"- 人工评测集抽检 **{golden_eval['n']}** 条：情感一致率 **{golden_eval['sentiment_agreement']}%**"
            f"（{golden_eval['sentiment_match']}/{golden_eval['n']}），主题完全一致率 **{golden_eval['aspect_exact_agreement']}%**，"
            f"主题命中率 **{golden_eval['aspect_hit_rate'] if golden_eval['aspect_hit_rate'] is not None else '-'}%**。"
        )
        lines.append("- 混淆矩阵（行 = 人工，列 = AI）：")
        lines.append("")
        labels = golden_eval["labels_cn"]
        rows = []
        for i, label in enumerate(labels):
            rows.append([label] + [golden_eval["confusion"][i][j] for j in range(len(labels))])
        lines.append(_md_table(["人工 \\ AI"] + [f"AI·{x}" for x in labels], rows))
    else:
        lines.append("- 当前场景暂无内置人工评测集（内置评测集为影视短评场景 60 条）。")
    if live_eval and live_eval.get("labeled", 0) > 0:
        lines.append(
            f"- 页面现场抽标：已标注 {live_eval['labeled']}/{live_eval.get('total', 0)} 条，"
            f"情感一致率 {live_eval['sentiment_agreement']}%，主题完全一致率 {live_eval['aspect_exact_agreement']}%。"
        )
    lines.append(
        f"- 整体置信度均值 {analysis['quality']['avg_confidence']}，低置信度（<0.6）占比 {analysis['quality']['low_conf_rate']}%，"
        f"抽取失败跳过 {k['n_skipped']} 条（失败率 {analysis['quality']['skip_rate']}%）。"
    )
    lines.append("")

    # ---- 附录 ----
    lines.append("## 附录：数据来源、口径与已知局限")
    lines.append("")
    clean_report = meta.get("clean_report") or {}
    lines.append(f"- **数据来源**：{SOURCE_CN.get(str(meta.get('source', 'demo')), str(meta.get('source', '-')))}。")
    lines.append(
        f"- **样本与清洗**：原始 {k['n_raw']} 条 → 有效 {k['n_valid']} 条 → 抽取失败跳过 {k['n_skipped']} 条"
        + (
            f"；清洗过滤：空内容 {clean_report.get('dropped_empty', 0)}、过短 {clean_report.get('dropped_too_short', 0)}、重复 {clean_report.get('dropped_duplicate', 0)}"
            if clean_report
            else ""
        )
        + "。"
    )
    lines.append(
        f"- **运行信息**：模式 {mode_text}，模型 `{meta.get('model', '-')}`，Prompt 版本 `{meta.get('prompt_version', PROMPT_VERSION)}`，"
        f"耗时 {format_seconds(eff['actual_seconds'])}，缓存命中 {meta.get('n_cache_hits', 0)} 条，"
        f"LLM 调用 {meta.get('usage', {}).get('calls', 0)} 次、重试 {meta.get('usage', {}).get('retries', 0)} 次。"
    )
    lines.append(
        "- **口径**：好评率 = 正向 / 有效评论数（二分类：好评 = 正向 + 中性）；主题提及数 = 提及该主题的去重评论数；"
        "负面提及率 = 负面条数 / 主题提及数；环比为按时间排序后前后各 50% 时段对比（各 ≥ 30 条才计算）；"
        "异常检测为按日负面率对比 [当日-28 天, 当日-7 天] 基线的 z 值（z ≥ 2 且升幅 ≥ 10pp 且当日样本 ≥ 5，跨度 < 14 天跳过）；"
        "优先级分 = 负面最高紧急度权重（高 100 / 中 50 / 低 10）+ min(负面条数, 10) × 4 + 负面提及率 × 20。"
    )
    lines.append(
        "- **已知局限**：LLM 逐条抽取存在误判，置信度为模型自评而非校准概率；评测集为单标注者、小样本且示例数据为合成数据；"
        "规则降级模式不调用大模型，置信度上限 0.5，仅用于无 Key 时可完整演示；主题采用固定枚举，跨场景不可直接比较。"
    )
    if meta.get("mode") != "llm":
        lines.append("- **注意**：本报告建立在规则降级模式结果之上，非大模型抽取结果；配置 LLM_API_KEY 后重新分析可获得大模型结果。")
    lines.append("")
    return "\n".join(lines)


def markdown_bytes(text: str) -> bytes:
    return text.encode("utf-8-sig")
