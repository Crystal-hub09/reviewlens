"""批量抽取管线：缓存 → 分批 LLM 抽取 → 校验 → 单条重试 → 失败跳过 → 入库。

- 不依赖 Streamlit，便于单测与脚本调用。
- 无 API Key 且未注入 client 时自动走 fallback 规则引擎（mode="rule"）。
- 进度回调签名：progress_cb(done, total, failed, phase)。

流程（PRD §9）：
1. LLM 模式下先查缓存（key = sha256(model|prompt_version|content)），命中直接复用；
2. 未命中的按 BATCH_SIZE（默认 20）分批调用；
3. 每批返回逐条过 schema 校验；缺失 / 校验失败的条目进入单条重试队列；
4. 整批调用失败 → 该批全部降级为逐条调用；
5. 单条重试 1 次仍失败 → 记入 failed（review_id + 中文原因），不阻塞其余评论；
6. 有效评论写入 reviews，方面写入 aspects；本次 run 落库（失败不影响返回）。
"""

from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Callable

import pandas as pd

from config import PROMPT_VERSION, batch_size, get_llm_config, llm_concurrency, taxonomy_tag_names
from fallback import analyze_review_rule
from llm_client import LLMClient, LLMError, Usage
from prompts import build_extraction_messages
from schema import ResultValidationError, normalize_review_result
from storage import Storage, new_run_id

ProgressCB = Callable[[int, int, int, str], None]


class _FakeUsage:
    """给 RuleClient 用的空用量对象。"""

    def as_dict(self) -> dict:
        return Usage().as_dict()


class RuleClient:
    """伪客户端：让「规则降级」与 LLM 模式共享同一条管线代码路径。"""

    model = "rule-engine"
    usage = _FakeUsage()


def cache_key(model: str, prompt_version: str, content: str) -> str:
    raw = f"{model}|{prompt_version}|{content}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _review_row(row: Any, res: dict) -> dict:
    return {
        "review_id": str(row.review_id),
        "content": str(row.content),
        "date": str(row.date or ""),
        "rating": _num(row.rating),
        "likes": int(row.likes or 0),
        "overall_sentiment": res["overall_sentiment"],
        "confidence": float(res["confidence"]),
        "summary": str(res.get("summary", "")),
    }


def _aspect_rows(review_id: str, res: dict) -> list[dict]:
    return [
        {
            "review_id": str(review_id),
            "aspect": a["aspect"],
            "sentiment": a["sentiment"],
            "evidence": a.get("evidence", ""),
            "confidence": float(a.get("confidence", 0.5)),
            "urgency": a.get("urgency", "low"),
        }
        for a in res.get("aspects", [])
    ]


def _extract_batch_map(payload: Any, batch: list[tuple[str, str]]) -> dict[str, dict]:
    """把模型返回的 {"results":[...]} 转成 review_id -> 原始结果。"""
    items = payload.get("results") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return {}
    by_id: dict[str, dict] = {}
    for it in items:
        if isinstance(it, dict) and it.get("review_id") is not None:
            key = str(it["review_id"]).strip()
            if key and key not in by_id:
                by_id[key] = it
    if not by_id and len(items) == len(batch):
        # 模型漏回 review_id 时，仅在条数严格一致时按顺序对齐
        for (rid, _), it in zip(batch, items):
            if isinstance(it, dict):
                by_id[rid] = it
    return by_id


def _call_extraction(client: Any, scenario_key: str, batch: list[tuple[str, str]]) -> Any:
    system, user = build_extraction_messages(scenario_key, batch)
    max_tokens = max(1024, 260 * len(batch) + 512)
    payload, _usage = client.complete_json(system, user, max_tokens=max_tokens, temperature=0.0)
    return payload


def _call_batch_safe(client: Any, scenario_key: str, batch: list[tuple[str, str]]) -> tuple[Any, str | None]:
    """并发批次的调用包装：把异常转成 (None, 原因)，不中断其他批次。"""
    try:
        return _call_extraction(client, scenario_key, batch), None
    except LLMError as err:
        return None, str(err)
    except Exception as err:  # noqa: BLE001 - 单批异常不拖垮整个分析
        return None, f"{type(err).__name__}: {str(err)[:160]}"


def _usage_delta(before: dict, after: dict) -> dict:
    keys = ("calls", "retries", "failures", "prompt_tokens", "completion_tokens")
    return {k: max(0, int(after.get(k, 0)) - int(before.get(k, 0))) for k in keys}


def run_analysis(
    clean_df: pd.DataFrame,
    scenario_key: str,
    *,
    llm_config: dict | None = None,
    client: Any | None = None,
    storage: Storage | None = None,
    progress_cb: ProgressCB | None = None,
    params: dict | None = None,
    use_cache: bool = True,
    source: str = "demo",
) -> dict:
    """对清洗后的评论执行方面级抽取，返回可直接驱动看板的结果 payload。

    payload = {"meta": {...}, "reviews": [...], "aspects": [...], "failed": [...]}
    """
    if clean_df is None or len(clean_df) == 0:
        raise ValueError("没有可分析的评论，请先完成数据清洗。")

    t0 = time.perf_counter()
    params = dict(params or {})
    total = int(len(clean_df))
    cfg = llm_config or get_llm_config()
    allowed = taxonomy_tag_names(scenario_key)
    progress_cb = progress_cb or (lambda done, total, failed, phase: None)
    storage = storage if storage is not None else Storage()

    mode = "llm" if (client is not None or cfg.get("configured")) else "rule"
    if mode == "llm" and client is None:
        client = LLMClient(cfg)
    if mode == "rule":
        client = RuleClient()
    model = str(getattr(client, "model", None) or cfg.get("model") or "unknown")

    run_id = new_run_id(scenario_key)
    created_at = datetime.now().isoformat(timespec="seconds")

    reviews_out: list[dict] = []
    aspects_out: list[dict] = []
    failed: list[dict] = []
    cache_hits = 0

    def accept(row: Any, norm: dict, key: str | None) -> None:
        """接受一条有效结果：写入结果列表并按需写缓存。"""
        reviews_out.append(_review_row(row, norm))
        aspects_out.extend(_aspect_rows(str(row.review_id), norm))
        if key is not None and mode == "llm":
            storage.cache_set(
                key,
                model,
                PROMPT_VERSION,
                {
                    "overall_sentiment": norm["overall_sentiment"],
                    "confidence": norm["confidence"],
                    "aspects": norm["aspects"],
                    "summary": norm["summary"],
                },
            )

    usage_before = client.usage.as_dict() if hasattr(client, "usage") else Usage().as_dict()

    if mode == "rule":
        rows = list(clean_df.itertuples(index=False))
        for i, row in enumerate(rows, start=1):
            norm = analyze_review_rule(
                str(row.review_id), str(row.content), _num(row.rating), scenario_key
            )
            accept(row, norm, None)
            if i % 10 == 0 or i == total:
                progress_cb(i, total, 0, "规则降级抽取")
    else:
        # ---- 1) 查缓存 + 收集待调用条目 ----
        pending: list[tuple[str, str, str, Any]] = []
        for row in clean_df.itertuples(index=False):
            rid, content = str(row.review_id), str(row.content)
            key = cache_key(model, PROMPT_VERSION, content)
            cached = storage.cache_get(key) if use_cache else None
            if isinstance(cached, dict) and cached.get("overall_sentiment"):
                cache_hits += 1
                accept(row, {**cached, "review_id": rid}, None)
            else:
                pending.append((rid, content, key, row))
        done = cache_hits
        progress_cb(done, total, 0, "命中缓存" if cache_hits else "开始调用大模型")

        # ---- 2) 分批调用（按 LLM_CONCURRENCY 并发，结果按原始批次顺序合并） ----
        bs = batch_size()
        chunks = [pending[start : start + bs] for start in range(0, len(pending), bs)]
        batch_results: dict[int, tuple[Any, str | None]] = {}
        if chunks:
            workers = min(llm_concurrency(), len(chunks))
            if workers <= 1:
                for idx, chunk in enumerate(chunks):
                    batch = [(rid, content) for rid, content, _key, _row in chunk]
                    t_batch = time.perf_counter()
                    batch_results[idx] = _call_batch_safe(client, scenario_key, batch)
                    done = min(total, cache_hits + sum(len(c) for c in chunks[: idx + 1]))
                    progress_cb(
                        done, total, 0,
                        f"LLM 批量抽取（第 {idx + 1}/{len(chunks)} 批 · {len(chunk)} 条 · 用时 {time.perf_counter() - t_batch:.1f}s）",
                    )
            else:
                progress_cb(
                    cache_hits, total, 0,
                    f"正在并行调用大模型（{len(chunks)} 批 · 每批 ≤{bs} 条 · {workers} 并发 · 已命中缓存 {cache_hits} 条）",
                )
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    future_to_idx = {}
                    for idx, chunk in enumerate(chunks):
                        batch = [(rid, content) for rid, content, _key, _row in chunk]
                        future_to_idx[pool.submit(_call_batch_safe, client, scenario_key, batch)] = idx
                    finished_batches = 0
                    finished_items = 0
                    for fut in as_completed(future_to_idx):
                        idx = future_to_idx[fut]
                        try:
                            batch_results[idx] = fut.result()
                        except Exception as err:  # pragma: no cover - 兜底
                            batch_results[idx] = (None, f"批次调用异常（{type(err).__name__}: {str(err)[:120]}）")
                        finished_batches += 1
                        finished_items += len(chunks[idx])
                        done = min(total, cache_hits + finished_items)
                        progress_cb(
                            done, total, 0,
                            f"LLM 批量抽取（完成 {finished_batches}/{len(chunks)} 批 · 已用 {time.perf_counter() - t0:.0f}s）",
                        )
        done = min(total, cache_hits + len(pending))

        retry_items: list[tuple[tuple[str, str, str, Any], str]] = []
        for idx, chunk in enumerate(chunks):
            payload, batch_err = batch_results.get(idx, (None, "批次未返回结果"))
            batch_map = (
                _extract_batch_map(payload, [(rid, content) for rid, content, _k, _r in chunk])
                if payload is not None
                else {}
            )
            if batch_err is None and not batch_map:
                batch_err = "模型返回中没有任何可用结果"
            for item in chunk:
                rid, content, key, row = item
                if batch_err is not None:
                    retry_items.append((item, f"整批调用失败（{batch_err}）"))
                    continue
                raw = batch_map.get(rid)
                if raw is None:
                    retry_items.append((item, "批次返回中缺少该条结果"))
                    continue
                try:
                    norm, _issues = normalize_review_result(
                        raw, review_id=rid, content=content, allowed_tags=allowed
                    )
                except ResultValidationError as err:
                    retry_items.append((item, f"结构校验失败（{err}）"))
                    continue
                accept(row, norm, key)

        # ---- 3) 单条重试 1 次；仍失败记入 failed ----
        for (rid, content, key, row), reason in retry_items:
            try:
                payload = _call_extraction(client, scenario_key, [(rid, content)])
                bmap = _extract_batch_map(payload, [(rid, content)])
                raw = bmap.get(rid)
                if raw is None and len(bmap) == 1:
                    raw = next(iter(bmap.values()))
                if raw is None:
                    raise ResultValidationError("重试返回中仍缺少该条结果")
                norm, _issues = normalize_review_result(
                    raw, review_id=rid, content=content, allowed_tags=allowed
                )
            except (LLMError, ResultValidationError) as err:
                failed.append({"review_id": rid, "reason": f"{reason}；单条重试仍失败：{err}"})
                progress_cb(done, total, len(failed), "单条重试失败")
                continue
            accept(row, norm, key)
            done = min(total, done + 1)
            progress_cb(done, total, len(failed), "单条重试成功")

    # 4) LLM 全部失败（Key 无效 / 断网等）→ 整体切换规则引擎兜底，保证页面仍有结果
    fallback_from_llm = False
    llm_failure_count = 0
    if mode == "llm" and total > 0 and not reviews_out and len(failed) == total:
        fallback_from_llm = True
        llm_failure_count = len(failed)
        mode = "rule"
        model = "rule-engine"
        failed = []
        rows = list(clean_df.itertuples(index=False))
        for i, row in enumerate(rows, start=1):
            norm = analyze_review_rule(
                str(row.review_id), str(row.content), _num(row.rating), scenario_key
            )
            accept(row, norm, None)
            if i % 10 == 0 or i == total:
                progress_cb(i, total, 0, "LLM 不可用，已切换规则降级")

    duration_s = round(max(0.0, time.perf_counter() - t0), 2)
    usage_after = client.usage.as_dict() if hasattr(client, "usage") else usage_before
    usage = _usage_delta(usage_before, usage_after) if (mode == "llm" or fallback_from_llm) else Usage().as_dict()

    meta = {
        "run_id": run_id,
        "scenario": scenario_key,
        "mode": mode,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "created_at": created_at,
        "source": source,
        "n_raw": total,
        "n_valid": len(reviews_out),
        "n_skipped": len(failed),
        "n_cache_hits": cache_hits,
        "n_aspects": len(aspects_out),
        "duration_s": duration_s,
        "params": params,
        "usage": usage,
    }
    if fallback_from_llm:
        meta["fallback_from"] = "llm"
        meta["llm_failure_count"] = llm_failure_count
    payload = {
        "meta": meta,
        "reviews": reviews_out,
        "aspects": aspects_out,
        "failed": failed,
    }

    # ---- 4) 落库（失败只记录，不影响返回） ----
    try:
        storage.save_run(meta, reviews_out, aspects_out)
    except Exception:
        meta["storage_error"] = True

    return payload
