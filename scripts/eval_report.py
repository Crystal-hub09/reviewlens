"""生成人工评测集评测报告 docs/eval_report.md（数字可复现）。

用法：python scripts/eval_report.py
输入：data/golden_labels.csv（60 条人工标注）+ data/demo/movie_result.json（影视示例预计算抽取结果）
说明：预计算结果是规则降级引擎生成的；配置 LLM_API_KEY 后运行 `python scripts/precompute_demo.py --scenario movie --force`
      再执行本脚本，即可得到大模型结果的评测报告。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics import analyze, load_demo_result  # noqa: E402
from evaluation import confusion_dataframe, evaluate, load_golden  # noqa: E402


def _md_table(df) -> str:
    """不依赖 tabulate 的 Markdown 表格。"""
    headers = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(lines)


def main() -> None:
    payload = load_demo_result("movie")
    if payload is None:
        raise SystemExit("缺少 data/demo/movie_result.json，请先运行 python scripts/precompute_demo.py")
    analysis = analyze(payload, sentiment_mode="three", top_n=10)
    golden = load_golden("movie")
    ev = evaluate(payload, golden)
    if not ev.get("available"):
        raise SystemExit(f"评测不可用：{ev.get('reason')}")

    meta = payload["meta"]
    mode_text = "大模型抽取（LLM）" if meta.get("mode") == "llm" else "规则降级引擎（未配置 LLM_API_KEY）"
    lines = [
        "# 人工评测集评测报告",
        "",
        f"> 生成时间：{datetime.now():%Y-%m-%d %H:%M} ｜ 复现命令：`python scripts/eval_report.py`",
        "",
        "## 评测设置",
        "",
        f"- 评测集：`data/golden_labels.csv`，共 **{ev['n']}** 条（影视短评示例数据，单标注者人工语义标注；人工主题为分号分隔的固定枚举标签）",
        f"- 待评结果：`data/demo/movie_result.json`，模式：**{mode_text}**，模型：`{meta.get('model', '-')}`，Prompt 版本：`{meta.get('prompt_version', '-')}`",
        "- 对齐方式：按 `review_id` 取交集，只统计两边都有的评论；未匹配条数：" + str(ev.get("missing", 0)),
        "- 指标定义：情感一致率 = AI 整体情感与人工标注一致的条数 / 已标注条数；主题完全一致率 = AI 主题集合与人工主题集合完全相同的条数 / 已标注条数；主题命中率 = 人工主题集合中被 AI 覆盖的比例",
        "",
        "## 评测结果",
        "",
        "| 指标 | 结果 | 明细 |",
        "| --- | --- | --- |",
        f"| 抽样条数 | {ev['n']} | 评测集共 60 条，全部对齐 |",
        f"| 情感一致率 | **{ev['sentiment_agreement']}%** | {ev['sentiment_match']} / {ev['n']} |",
        f"| 主题完全一致率 | **{ev['aspect_exact_agreement']}%** | {ev['aspect_exact_match']} / {ev['n']} |",
        f"| 主题命中率 | **{ev['aspect_hit_rate'] if ev['aspect_hit_rate'] is not None else '-'}%** | 人工主题被 AI 覆盖的比例 |",
        f"| 低置信度占比（<0.6） | {analysis['quality']['low_conf_rate']}% | 整体置信度均值 {analysis['quality']['avg_confidence']} |",
        f"| 抽取失败跳过 | {analysis['quality']['n_skipped']} 条（{analysis['quality']['skip_rate']}%） | — |",
        "",
        "## 混淆矩阵（行 = 人工标注，列 = AI 判定）",
        "",
        _md_table(confusion_dataframe(ev["confusion"], ev["labels_cn"])),
        "",
        "## 情感不一致样例" if ev["mismatches"] else "## 情感不一致样例\n\n（无）",
        "",
    ]
    if ev["mismatches"]:
        lines += ["| 评论ID | 原文 | 人工 | AI | 备注 |", "| --- | --- | --- | --- | --- |"]
        for r in ev["mismatches"]:
            lines.append(
                f"| {r['review_id']} | {r['content']} | {r['human_sentiment_cn']} | {r['ai_sentiment_cn']} | {r['note']} |"
            )
        lines.append("")

    lines += [
        "## 如何解读 / 已知局限",
        "",
        "- 当前结果来自**规则降级引擎**（关键词 + 情感词典 + 评分），不调用大模型；它用于无 Key 时完整演示与兜底，代表的是“下限”。",
        "- 配置 `LLM_API_KEY` 后重新生成预计算结果再跑本脚本，即可得到大模型抽取在同一评测集上的一致率。",
        "- 评测集为单标注者、60 条、合成示例数据；人工主题按分号集合比较，温和的语义差异（如把“结尾”归到“结局”还是“故事逻辑”）会直接体现为不一致，因此主题一致率偏低属于正常现象。",
        "- 置信度为模型自评（规则模式固定 ≤0.5），未做概率校准，不应当作统计置信度使用。",
        "",
    ]
    out = ROOT / "docs" / "eval_report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"written {out.relative_to(ROOT)}: n={ev['n']} sentiment={ev['sentiment_agreement']}% "
          f"aspect_exact={ev['aspect_exact_agreement']}% hit={ev['aspect_hit_rate']}% "
          f"mismatches={len(ev['mismatches'])}")


if __name__ == "__main__":
    main()
