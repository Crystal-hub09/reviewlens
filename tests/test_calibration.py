"""人工校准：数据叠加、反馈样本导出、SQLite 持久化与页面校准闭环。"""

from __future__ import annotations

import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from analytics import analyze, load_demo_result
from calibration import apply_calibrations, calibration_jsonl, calibration_samples
from storage import Storage


def test_apply_calibrations_overrides_sentiment_and_topics():
    payload = load_demo_result("movie")
    target = next(r for r in payload["reviews"] if r["overall_sentiment"] == "positive")
    rid = str(target["review_id"])
    cals = {rid: {"sentiment": "negative", "topics": ["故事逻辑", "节奏"], "updated_at": "2026-12-16T12:00:00"}}
    eff = apply_calibrations(payload, cals)

    # 原始 payload 不被修改
    assert target["overall_sentiment"] == "positive"
    assert not target.get("calibrated")

    new_review = next(r for r in eff["reviews"] if r["review_id"] == rid)
    assert new_review["overall_sentiment"] == "negative"
    assert new_review["calibrated"] is True and new_review["confidence"] == 1.0
    mine = [a for a in eff["aspects"] if a["review_id"] == rid]
    assert [a["aspect"] for a in mine] == ["故事逻辑", "节奏"]
    assert all(a["manual"] is True and a["sentiment"] == "negative" for a in mine)
    # 未校准评论保持原样
    other = next(r for r in eff["reviews"] if r["review_id"] != rid)
    assert not other.get("calibrated")

    base_analysis = analyze(payload)
    eff_analysis = analyze(eff)
    assert eff_analysis["kpis"]["negative"] == base_analysis["kpis"]["negative"] + 1
    assert eff_analysis["kpis"]["positive"] == base_analysis["kpis"]["positive"] - 1
    assert eff_analysis["kpis"]["n_valid"] == base_analysis["kpis"]["n_valid"]


def test_apply_calibrations_empty_topics_means_no_topic_and_sentiment_only_keeps_aspects():
    payload = load_demo_result("movie")
    rid = str(payload["reviews"][0]["review_id"])
    eff = apply_calibrations(payload, {rid: {"sentiment": "neutral", "topics": []}})
    assert [a for a in eff["aspects"] if a["review_id"] == rid] == []

    # topics=None 表示只校准情感，保留原有方面
    only_senti = apply_calibrations(payload, {rid: {"sentiment": "negative", "topics": None}})
    original_aspects = [a for a in payload["aspects"] if a["review_id"] == rid]
    assert [a for a in only_senti["aspects"] if a["review_id"] == rid] == original_aspects
    assert apply_calibrations(payload, {}) is payload


def test_calibration_samples_and_jsonl():
    payload = load_demo_result("movie")
    rid = str(payload["reviews"][0]["review_id"])
    cals = {rid: {"sentiment": "negative", "topics": ["节奏"], "updated_at": "2026-12-16T12:00:00"}}
    samples = calibration_samples(payload, cals)
    assert len(samples) == 1
    assert samples[0]["review_id"] == rid
    assert samples[0]["human"] == {"sentiment": "negative", "topics": ["节奏"]}
    assert samples[0]["ai"]["sentiment"] == payload["reviews"][0]["overall_sentiment"]
    lines = calibration_jsonl(payload, cals).decode("utf-8").strip().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["review_id"] == rid
    assert calibration_jsonl(payload, {}) == b""


def test_storage_calibrations_crud(tmp_path):
    storage = Storage(tmp_path / "calib.db")
    assert storage.get_calibrations("r1") == {}
    storage.set_calibration("r1", "M001", "negative", ["节奏", " 台词 ", ""])
    storage.set_calibration("r1", "M002", "bogus", [])
    cals = storage.get_calibrations("r1")
    assert cals["M001"]["sentiment"] == "negative"
    assert cals["M001"]["topics"] == ["节奏", "台词"]
    assert cals["M002"]["sentiment"] is None
    storage.delete_calibration("r1", "M001")
    assert "M001" not in storage.get_calibrations("r1")
    assert storage.get_calibrations("r2") == {}


def test_app_manual_calibration_updates_analysis_and_exports(tmp_path):
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=90).run()
    run_id = str(at.session_state["result_payload"]["meta"]["run_id"])
    at.session_state["storage"] = Storage(tmp_path / "calib.db")

    [r for r in at.radio if r.label == "页面导航"][0].set_value("溯源质检").run()
    assert len(at.exception) == 0
    assert any("人工校准" in s.value for s in at.subheader)
    rid = str(at.session_state["calib_review_id"])
    base_rev = next(r for r in load_demo_result("movie")["reviews"] if r["review_id"] == rid)
    new_cn = "负向" if base_rev["overall_sentiment"] != "negative" else "正向"
    new_key = "negative" if new_cn == "负向" else "positive"

    at.get_by_key(f"calib_sent_{rid}_0").set_value(new_cn).run()
    assert len(at.exception) == 0
    at.get_by_key(f"calib_save_{rid}").click().run()
    assert len(at.exception) == 0

    cals = at.session_state["storage"].get_calibrations(run_id)
    assert rid in cals and cals[rid]["sentiment"] == new_key
    md = " ".join(m.value for m in at.markdown)
    assert "已校准 **1** 条" in md
    assert any(d.key == "dl_calib_jsonl" for d in at.get("download_button"))

    # 看板按校正结果重算：有效评论数不变，情感分布变化
    base_analysis = analyze(load_demo_result("movie"))
    eff_analysis = at.session_state["_analysis"]
    assert eff_analysis["kpis"]["n_valid"] == base_analysis["kpis"]["n_valid"] == 66
    assert eff_analysis["kpis"][new_key] == base_analysis["kpis"][new_key] + 1

    # 撤销校准后恢复原始统计
    at.get_by_key(f"calib_reset_{rid}").click().run()
    assert len(at.exception) == 0
    assert at.session_state["storage"].get_calibrations(run_id) == {}
    assert not any(d.key == "dl_calib_jsonl" for d in at.get("download_button"))
    assert at.session_state["_analysis"]["kpis"][new_key] == base_analysis["kpis"][new_key]
