"""清洗模块与页面骨架的单元测试（无需任何 LLM / 网络）。"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from cleaning import (
    CleaningError,
    clean_reviews,
    guess_mapping,
    load_demo_reviews,
    mask_pii,
    normalize_text,
    read_csv_bytes,
    read_excel_bytes,
    report_steps,
    text_to_dataframe,
)

DEMO_MAPPING = {
    "content": "content",
    "date": "date",
    "rating": "rating",
    "likes": "likes",
    "review_id": "review_id",
}


def test_normalize_text_strips_html_url_and_spaces():
    assert normalize_text("  很好用 http://x.com <b>赞</b>  ") == "很好用 赞"
    assert normalize_text(None) == ""
    assert normalize_text("含\u200b零宽\ufeff字符") == "含零宽字符"


def test_mask_pii_masks_phone_and_email():
    masked = mask_pii("手机13812345678 邮箱 a@b.com")
    assert "13812345678" not in masked
    assert "138****5678" in masked
    assert "***@***" in masked


def test_clean_reviews_filters_invalid_rows_and_reports():
    raw = pd.DataFrame(
        {
            "评论内容": ["很好用 http://x.com <b>赞</b>", "  ", "很好用 http://x.com <b>赞</b>", "短", "手机13812345678 联系 a@b.com 真的不错", None, "另一个评论"],
            "时间": ["2026-12-01", "2026-12-01", "2026-12-02", "bad-date", "2026/12/03", "2026-12-04", "2026-12-05"],
            "评分": [5, 4, 3, "x", 10, 4, 0],
            "点赞": [1, 2, 3, 4, 5, 6, 7],
        }
    )
    mapping = {"content": "评论内容", "date": "时间", "rating": "评分", "likes": "点赞", "review_id": None}
    clean, report = clean_reviews(raw, mapping)

    assert list(clean.columns) == ["review_id", "content", "date", "rating", "likes"]
    assert report["raw_rows"] == 7
    assert report["dropped_empty"] == 2          # 空白 + None
    assert report["dropped_too_short"] == 1      # "短"
    assert report["dropped_duplicate"] == 1      # 清洗后与首条相同
    assert report["kept"] == 3
    assert report["bad_ratings"] == 2            # 10 与 0
    assert report["has_date"] is True
    assert report["date_min"] == "2026-12-01"
    assert report["date_max"] == "2026-12-05"
    assert "13812345678" not in " ".join(clean["content"])
    assert clean["review_id"].tolist() == ["R0001", "R0002", "R0003"]
    assert report_steps(report)[-1]["剩余条数"] == 3


def test_clean_reviews_requires_content_column():
    raw = pd.DataFrame({"文本": ["不错"]})
    with pytest.raises(CleaningError):
        clean_reviews(raw, {"content": None})


def test_clean_reviews_raises_when_all_rows_dropped():
    raw = pd.DataFrame({"content": ["", "a", "b"]})
    with pytest.raises(CleaningError):
        clean_reviews(raw, {"content": "content"})


def test_missing_date_column_is_allowed():
    raw = pd.DataFrame({"content": ["这家店服务很好", "味道也不错"], "rating": [5, 4]})
    clean, report = clean_reviews(raw, {"content": "content", "rating": "rating"})
    assert report["has_date"] is False
    assert clean["date"].tolist() == ["", ""]
    assert clean["likes"].tolist() == [0, 0]


def test_guess_mapping_recognizes_chinese_and_english_names():
    guessed = guess_mapping(["评论内容", "评论时间", "评分", "点赞数", "评论ID"])
    assert guessed == {"content": "评论内容", "date": "评论时间", "rating": "评分", "likes": "点赞数", "review_id": "评论ID"}


def test_read_csv_bytes_supports_gb18030():
    csv_text = "评论内容,评分\n质量很好,5\n物流太慢,2\n"
    df = read_csv_bytes(csv_text.encode("gb18030"))
    assert len(df) == 2
    assert df.iloc[0]["评论内容"] == "质量很好"


def test_read_csv_bytes_rejects_empty_file():
    with pytest.raises(CleaningError):
        read_csv_bytes(b"")


def test_read_excel_bytes_roundtrip_and_errors():
    raw = pd.DataFrame({"评论内容": ["很好用", "物流太慢"], "评分": [5, 2], "评论ID": ["E01", "E02"]})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        raw.to_excel(writer, index=False, sheet_name="评论")
    df = read_excel_bytes(buf.getvalue())
    assert list(df.columns) == ["评论内容", "评分", "评论ID"]
    assert len(df) == 2 and str(df.iloc[0]["评论内容"]) == "很好用"
    with pytest.raises(CleaningError):
        read_excel_bytes(b"")
    with pytest.raises(CleaningError):
        read_excel_bytes(b"not-an-excel-file")


def test_text_to_dataframe_splits_lines_and_rejects_empty():
    df = text_to_dataframe("第一条评论\n\n  第二条评论  \r\n第三条评论")
    assert list(df.columns) == ["评论ID", "评论内容"]
    assert [r["评论内容"] for r in df.to_dict("records")] == ["第一条评论", "第二条评论", "第三条评论"]
    assert list(df["评论ID"]) == ["P0001", "P0002", "P0003"]
    with pytest.raises(CleaningError):
        text_to_dataframe("   \n  ")
    with pytest.raises(CleaningError):
        text_to_dataframe("\n".join(f"评论{i}" for i in range(5001)))


def test_app_paste_text_import_then_analyze():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=90).run()
    [r for r in at.radio if r.label == "页面导航"][0].set_value("数据导入").run()
    [b for b in at.button if b.key == "import_paste_toggle"][0].click().run()
    at.text_area[0].set_value("节奏紧凑，演员在线，推荐。\n剧情逻辑混乱，结尾太仓促了。\n画面很美，但节奏偏慢。").run()
    [b for b in at.button if b.label == "导入粘贴文本并继续"][0].click().run()
    assert len(at.exception) == 0
    md = " ".join(m.value for m in at.markdown)
    assert "待分析 · 尚未替换看板" in md
    assert "粘贴文本" in md and "3 行" in md
    assert "待分析数据" in md and "粘贴文本 · 3 条" in md
    [b for b in at.button if b.label.startswith("开始分析（")][0].click().run()
    assert len(at.exception) == 0
    assert "有效评论数</span><span class=\"rl-kpi-value\">3<small>条</small>" in " ".join(m.value for m in at.markdown)


@pytest.mark.parametrize("scenario", ["movie", "ecommerce", "app"])
def test_demo_data_all_scenarios_clean(scenario):
    raw = load_demo_reviews(scenario)
    clean, report = clean_reviews(raw, DEMO_MAPPING)
    assert report["kept"] == len(clean) > 0
    assert report["has_date"] is True
    assert report["raw_rows"] == len(raw)


def test_movie_demo_has_negative_spike_for_anomaly_demo():
    raw = load_demo_reviews("movie")
    neg = raw["rating"].fillna(3) <= 2
    by_day = raw.assign(neg=neg).groupby("date")["neg"].agg(["sum", "size"])
    spike = by_day.loc["2026-12-03"]
    assert spike["size"] >= 5
    assert spike["sum"] / spike["size"] >= 0.5


def test_app_smoke_default_and_scenario_switch():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=60).run()
    assert len(at.exception) == 0
    nav = [r for r in at.radio if r.label == "页面导航"][0]
    assert list(nav.options) == ["核心看板", "数据导入", "溯源质检", "AI 行动中心"]
    kpi_md = " ".join(m.value for m in at.markdown)
    assert '有效评论数</span><span class="rl-kpi-value">99<small>条</small>' in kpi_md
    assert '整体好评率</span><span class="rl-kpi-value">44.4%' in kpi_md

    at.selectbox[0].set_value("ecommerce").run()
    assert len(at.exception) == 0
    kpi_md = " ".join(m.value for m in at.markdown)
    assert '有效评论数</span><span class="rl-kpi-value">99<small>条</small>' in kpi_md
    assert '高频核心主题 TOP1</span><span class="rl-kpi-value rl-topic">质量做工' in kpi_md
