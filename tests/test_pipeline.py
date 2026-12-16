"""Day 2 单测：schema 校验、JSON 解析、规则降级、批量管线（缓存/重试/跳过）、存储降级。"""

from __future__ import annotations

import re

import pandas as pd
import pytest

from cleaning import clean_reviews, load_demo_reviews
from config import taxonomy_tag_names
from fallback import analyze_review_rule
from llm_client import LLMError, parse_json_loose
from pipeline import cache_key, run_analysis
from schema import ResultValidationError, normalize_review_result
from storage import Storage

DEMO_MAPPING = {"content": "content", "date": "date", "rating": "rating", "likes": "likes", "review_id": "review_id"}


# ---------------------------------------------------------------------------
# 测试替身：不联网的假 LLM 客户端
# ---------------------------------------------------------------------------
class _FakeUsage:
    def __init__(self) -> None:
        self.data = {"calls": 0, "retries": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0}

    def as_dict(self) -> dict:
        return dict(self.data)


class FakeClient:
    model = "fake-llm"

    def __init__(self, handler) -> None:
        self.handler = handler
        self.usage = _FakeUsage()
        self.calls: list[list[tuple[str, str]]] = []

    def complete_json(self, system: str, user: str, *, max_tokens: int = 2048, temperature: float = 0.0):
        batch = re.findall(r'<review id="([^"]+)">(.*?)</review>', user, re.S)
        self.calls.append(batch)
        self.usage.data["calls"] += 1
        out = self.handler(batch, len(self.calls))
        if isinstance(out, Exception):
            raise out
        return out, {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}


def _good_item(rid: str, text: str) -> dict:
    return {
        "review_id": rid,
        "overall_sentiment": "positive",
        "confidence": 0.9,
        "aspects": [
            {"aspect": "节奏", "sentiment": "positive", "evidence": text[:4], "confidence": 0.8, "urgency": "low"}
        ],
        "summary": "节奏不错",
    }


def _make_df(n: int = 2) -> pd.DataFrame:
    rows = []
    for i in range(1, n + 1):
        rows.append(
            {
                "review_id": f"T{i:03d}",
                "content": f"第{i}条评论节奏紧凑推荐去看",
                "date": "2026-12-01",
                "rating": 5.0,
                "likes": i,
            }
        )
    return pd.DataFrame(rows)


def _ok_handler(batch, call_no):
    return {"results": [_good_item(rid, text) for rid, text in batch]}


# ---------------------------------------------------------------------------
# schema 校验
# ---------------------------------------------------------------------------
def test_schema_drops_unknown_tag_and_keeps_enum():
    raw = {
        "review_id": "R1",
        "overall_sentiment": "positive",
        "confidence": 0.9,
        "aspects": [
            {"aspect": "节奏", "sentiment": "positive", "evidence": "节奏紧凑", "confidence": 0.8},
            {"aspect": "自创标签", "sentiment": "negative", "evidence": "某片段", "confidence": 0.8},
        ],
        "summary": "不错",
    }
    norm, issues = normalize_review_result(
        raw, review_id="R1", content="节奏紧凑，好看", allowed_tags=["节奏", "结局"]
    )
    assert [a["aspect"] for a in norm["aspects"]] == ["节奏"]
    assert any("未知标签" in i for i in issues)


def test_schema_evidence_not_substring_lowers_confidence():
    raw = {
        "overall_sentiment": "negative",
        "confidence": 0.9,
        "aspects": [{"aspect": "节奏", "sentiment": "negative", "evidence": "原文里没有这句", "confidence": 0.95}],
        "summary": "x",
    }
    norm, issues = normalize_review_result(
        raw, review_id="R1", content="节奏拖沓得要命", allowed_tags=["节奏"]
    )
    assert norm["aspects"][0]["confidence"] <= 0.3
    assert any("非原文子串" in i or "不是原文子串" in i for i in issues)


def test_schema_truncates_aspects_and_summary_and_maps_aliases():
    raw = {
        "overall_sentiment": "正向",
        "confidence": 1.8,
        "aspects": [
            {"aspect": tag, "sentiment": "负向", "evidence": "abcd", "confidence": 0.7, "urgency": "高"}
            for tag in ["A", "B", "C", "D"]
        ],
        "summary": "一" * 40,
    }
    norm, issues = normalize_review_result(raw, review_id="R1", content="abcd", allowed_tags=["A", "B", "C", "D"])
    assert norm["overall_sentiment"] == "positive"
    assert norm["confidence"] == 1.0
    assert len(norm["aspects"]) == 3
    assert norm["aspects"][0]["sentiment"] == "negative"
    assert norm["aspects"][0]["urgency"] == "high"
    assert len(norm["summary"]) == 25
    assert any("截断" in i for i in issues)


def test_schema_invalid_overall_uses_aspect_majority_or_raises():
    raw = {
        "overall_sentiment": "不知道",
        "aspects": [
            {"aspect": "节奏", "sentiment": "negative", "evidence": "拖沓"},
            {"aspect": "结局", "sentiment": "negative", "evidence": "拖沓"},
        ],
    }
    norm, _ = normalize_review_result(raw, review_id="R1", content="节奏拖沓", allowed_tags=["节奏", "结局"])
    assert norm["overall_sentiment"] == "negative"

    with pytest.raises(ResultValidationError):
        normalize_review_result({"aspects": []}, review_id="R1", content="x", allowed_tags=[])
    with pytest.raises(ResultValidationError):
        normalize_review_result(["not", "dict"], review_id="R1", content="x", allowed_tags=[])


# ---------------------------------------------------------------------------
# JSON 宽松解析
# ---------------------------------------------------------------------------
def test_parse_json_loose_handles_fences_and_noise():
    assert parse_json_loose('{"a": 1}') == {"a": 1}
    assert parse_json_loose('```json\n{"results": []}\n```') == {"results": []}
    assert parse_json_loose('好的，结果如下：{"results": [1, 2]} 以上') == {"results": [1, 2]}
    assert parse_json_loose("不是 JSON") is None
    assert parse_json_loose("") is None


# ---------------------------------------------------------------------------
# 规则降级
# ---------------------------------------------------------------------------
def test_rule_fallback_on_demo_movie_is_consistent():
    raw = load_demo_reviews("movie")
    clean, _ = clean_reviews(raw, DEMO_MAPPING)
    allowed = set(taxonomy_tag_names("movie"))
    for row in clean.itertuples(index=False):
        res = analyze_review_rule(row.review_id, row.content, row.rating, "movie")
        assert res["overall_sentiment"] in {"positive", "neutral", "negative"}
        assert 0 < res["confidence"] <= 0.5
        assert len(res["aspects"]) <= 3
        for a in res["aspects"]:
            assert a["aspect"] in allowed
            assert a["evidence"] and a["evidence"] in row.content
            assert a["confidence"] <= 0.5
    # 评分 2 的负面评论：整体必须 negative
    neg_row = clean[clean["rating"] == 2].iloc[0]
    assert analyze_review_rule(neg_row["review_id"], neg_row["content"], neg_row["rating"], "movie")[
        "overall_sentiment"
    ] == "negative"


def test_rule_fallback_handles_negation_in_aspect_clause():
    res = analyze_review_rule("X1", "演员和角色特别搭，配角也没有一个出戏的。", 5, "movie")
    acting = [a for a in res["aspects"] if a["aspect"] == "演员演技"]
    assert acting and acting[0]["sentiment"] == "positive"


def test_rule_fallback_without_rating_uses_lexicon():
    res = analyze_review_rule("X2", "节奏拖沓得要命，结局烂尾了。", None, "movie")
    assert res["overall_sentiment"] == "negative"
    assert {a["aspect"] for a in res["aspects"]} >= {"节奏", "结局"}


# ---------------------------------------------------------------------------
# 管线：规则模式 / LLM 模式 / 缓存 / 重试 / 跳过
# ---------------------------------------------------------------------------
def test_run_analysis_rule_mode_returns_full_payload(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    clean, _ = clean_reviews(load_demo_reviews("app"), DEMO_MAPPING)
    progress: list[tuple] = []
    payload = run_analysis(
        clean, "app", llm_config={"api_key": ""}, storage=storage,
        progress_cb=lambda d, t, f, p: progress.append((d, t, f)),
        params={"sentiment_mode": "three", "top_n": 10},
    )
    meta = payload["meta"]
    assert meta["mode"] == "rule" and meta["model"] == "rule-engine"
    assert meta["n_valid"] == len(clean) == meta["n_raw"] == 99
    assert payload["failed"] == []
    assert progress[-1] == (99, 99, 0)
    assert len(payload["reviews"]) == 99 and len(payload["aspects"]) > 30
    assert storage.recent_runs("app")[0]["run_id"] == meta["run_id"]


def test_run_analysis_llm_mode_and_cache_hits(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(2)
    client = FakeClient(_ok_handler)
    payload = run_analysis(df, "movie", client=client, storage=storage, source="upload")
    meta = payload["meta"]
    assert meta["mode"] == "llm" and meta["model"] == "fake-llm"
    assert meta["n_valid"] == 2 and meta["n_skipped"] == 0
    assert meta["usage"]["calls"] == 1 and meta["n_cache_hits"] == 0
    assert client.calls[0][0][0] == "T001"
    assert payload["aspects"][0]["aspect"] == "节奏"
    assert meta["duration_s"] >= 0

    # 第二次运行：同模型同 Prompt 版本同内容 → 全部命中缓存，不再调用
    client2 = FakeClient(_ok_handler)
    payload2 = run_analysis(df, "movie", client=client2, storage=storage, source="upload")
    assert client2.calls == []
    assert payload2["meta"]["n_cache_hits"] == 2 and payload2["meta"]["usage"]["calls"] == 0
    assert payload2["meta"]["n_valid"] == 2


def test_run_analysis_retries_single_item_once_then_succeeds(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(2)

    def handler(batch, call_no):
        if len(batch) > 1:
            return {
                "results": [
                    _good_item(batch[0][0], batch[0][1]),
                    {"review_id": batch[1][0], "overall_sentiment": "??", "aspects": []},  # 校验失败
                ]
            }
        rid, text = batch[0]
        return {"results": [_good_item(rid, text)]}

    client = FakeClient(handler)
    payload = run_analysis(df, "movie", client=client, storage=storage)
    assert payload["meta"]["n_valid"] == 2 and payload["failed"] == []
    # 1 次整批 + 1 次单条重试
    assert [len(c) for c in client.calls] == [2, 1]
    assert payload["meta"]["usage"]["calls"] == 2


def test_run_analysis_skips_item_after_retry_failure(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(2)

    def handler(batch, call_no):
        out = []
        for rid, text in batch:
            if rid == "T002":
                out.append({"review_id": rid, "overall_sentiment": "未知", "aspects": []})
            else:
                out.append(_good_item(rid, text))
        return {"results": out}

    client = FakeClient(handler)
    payload = run_analysis(df, "movie", client=client, storage=storage)
    meta = payload["meta"]
    assert meta["n_valid"] == 1 and meta["n_skipped"] == 1
    assert [r["review_id"] for r in payload["reviews"]] == ["T001"]
    assert payload["failed"][0]["review_id"] == "T002"
    assert "单条重试仍失败" in payload["failed"][0]["reason"]
    assert len(client.calls) == 2  # 整批 + 1 次单条重试


def test_run_analysis_batch_error_falls_back_to_single_calls(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(2)

    def handler(batch, call_no):
        if len(batch) > 1:
            raise LLMError("连接超时")
        rid, text = batch[0]
        return {"results": [_good_item(rid, text)]}

    client = FakeClient(handler)
    payload = run_analysis(df, "movie", client=client, storage=storage)
    assert payload["meta"]["n_valid"] == 2 and payload["failed"] == []
    assert [len(c) for c in client.calls] == [2, 1, 1]


def test_run_analysis_all_fail_does_not_crash(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(1)
    client = FakeClient(lambda batch, n: LLMError("服务不可用"))
    payload = run_analysis(df, "movie", client=client, storage=storage)
    # 全部评论调用失败 → 整体切换规则引擎兜底，页面不空
    meta = payload["meta"]
    assert meta["fallback_from"] == "llm" and meta["llm_failure_count"] == 1
    assert meta["mode"] == "rule" and meta["n_valid"] == 1 and meta["n_skipped"] == 0
    assert payload["failed"] == [] and len(payload["reviews"]) == 1
    # 失败结果不写缓存
    key = cache_key("fake-llm", "v1.0", df.iloc[0]["content"])
    assert storage.cache_get(key) is None


def test_run_analysis_requires_non_empty_df(tmp_path):
    with pytest.raises(ValueError):
        run_analysis(pd.DataFrame(columns=["review_id", "content"]), "movie", storage=Storage(db_path=tmp_path / "a.db"))


# ---------------------------------------------------------------------------
# 存储降级
# ---------------------------------------------------------------------------
def test_storage_falls_back_to_memory_when_path_unusable(tmp_path):
    storage = Storage(db_path=tmp_path)  # 传目录 → SQLite 打开失败 → 内存模式
    assert storage.mode == "memory"
    storage.cache_set("k", "m", "v1.0", {"overall_sentiment": "positive"})
    assert storage.cache_get("k") == {"overall_sentiment": "positive"}
    meta = {"run_id": "r1", "scenario": "movie", "created_at": "2026-12-15T21:00:00", "params": {"top_n": 10}}
    storage.save_run(meta, [{"review_id": "R1", "content": "好", "overall_sentiment": "positive"}], [])
    assert storage.recent_runs("movie")[0]["run_id"] == "r1"
    storage.set_task("r1", "节奏", "doing")
    assert storage.get_tasks("r1") == {"节奏": "doing"}


def test_run_analysis_total_llm_failure_falls_back_to_rule(tmp_path):
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(2)
    client = FakeClient(lambda batch, n: LLMError("401 无效 Key"))
    payload = run_analysis(df, "movie", client=client, storage=storage)
    meta = payload["meta"]
    assert meta["mode"] == "rule" and meta["model"] == "rule-engine"
    assert meta.get("fallback_from") == "llm" and meta["llm_failure_count"] == 2
    assert meta["n_valid"] == 2 and meta["n_skipped"] == 0
    assert payload["failed"] == [] and len(payload["reviews"]) == 2
    assert [len(c) for c in client.calls] == [2, 1, 1]  # 整批 + 两次单条重试


# ---------------------------------------------------------------------------
# 速度优化：Qwen 关闭思考模式、并发批量、线上默认参数
# ---------------------------------------------------------------------------
def test_llm_client_disables_qwen_thinking_and_falls_back(monkeypatch):
    import sys
    import types
    from llm_client import LLMClient

    calls: list[dict] = []

    class FakeAPIError(Exception):
        status_code = 400

    class FakeCompletions:
        def __init__(self, reject_thinking: bool) -> None:
            self.reject_thinking = reject_thinking

        def create(self, **kwargs):
            calls.append(kwargs)
            if self.reject_thinking and "extra_body" in kwargs:
                raise FakeAPIError("Unrecognized request argument: enable_thinking")
            msg = types.SimpleNamespace(content='{"results": []}')
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=msg)],
                usage=types.SimpleNamespace(prompt_tokens=5, completion_tokens=7),
            )

    def install(reject_thinking: bool) -> None:
        fake = types.ModuleType("openai")

        class OpenAI:
            def __init__(self, **kw):
                self.chat = types.SimpleNamespace(completions=FakeCompletions(reject_thinking))

        fake.OpenAI = OpenAI
        monkeypatch.setitem(sys.modules, "openai", fake)

    # 1) 百炼 Qwen：首次带 enable_thinking=False；端点不认识该参数时 400 回退去掉参数重试
    install(reject_thinking=True)
    client = LLMClient(
        {"api_key": "sk-test", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
        backoff=0.0,
    )
    parsed, usage = client.complete_json("s", "u", max_tokens=100)
    assert parsed == {"results": []} and usage["total_tokens"] == 12
    assert calls[0]["extra_body"] == {"enable_thinking": False}
    assert "extra_body" not in calls[1] and client.usage.retries == 1

    # 2) 非百炼端点（DeepSeek）：不注入 enable_thinking
    calls.clear()
    install(reject_thinking=False)
    client2 = LLMClient(
        {"api_key": "sk-test", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
        backoff=0.0,
    )
    client2.complete_json("s", "u", max_tokens=100)
    assert "extra_body" not in calls[0]


def test_run_analysis_parallel_batches_preserve_order_and_overlap(monkeypatch, tmp_path):
    import threading
    import time

    monkeypatch.setenv("BATCH_SIZE", "5")
    monkeypatch.setenv("LLM_CONCURRENCY", "3")
    storage = Storage(db_path=tmp_path / "app.db")
    df = _make_df(15)
    lock = threading.Lock()
    state = {"cur": 0, "max": 0, "calls": 0}

    def handler(batch, call_no):
        with lock:
            state["cur"] += 1
            state["max"] = max(state["max"], state["cur"])
            state["calls"] += 1
        time.sleep(0.12)
        with lock:
            state["cur"] -= 1
        return {"results": [_good_item(rid, text) for rid, text in batch]}

    client = FakeClient(handler)
    phases: list[tuple[int, str]] = []
    payload = run_analysis(
        df, "movie", client=client, storage=storage,
        progress_cb=lambda d, t, f, p: phases.append((d, p)),
    )
    assert [r["review_id"] for r in payload["reviews"]] == [f"T{i:03d}" for i in range(1, 16)]
    assert payload["meta"]["n_valid"] == 15 and payload["failed"] == []
    assert state["calls"] == 3 and state["max"] >= 2
    assert any("并行" in p or "完成" in p for _, p in phases)


def test_online_latency_defaults(monkeypatch):
    import config

    monkeypatch.setattr(config, "_secret", lambda key: None)
    for key in ("BATCH_SIZE", "LLM_TIMEOUT", "LLM_CONCURRENCY"):
        monkeypatch.delenv(key, raising=False)
    assert config.batch_size() == 10
    assert config.llm_timeout() == 120
    assert config.llm_concurrency() == 4
