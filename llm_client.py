"""OpenAI 兼容 LLM 客户端：JSON 模式、超时重试、宽松 JSON 解析、用量统计。

兼容 DeepSeek / 通义千问（DashScope 兼容模式）/ OpenAI 等任意 OpenAI 兼容端点。
- 密钥只从 get_llm_config() 读取（环境变量 / .env / st.secrets），禁止硬编码。
- 单次调用失败按指数退避重试（默认最多 2 次）；4xx（除 408/409/429）不重试。
- 若端点不支持 response_format={"type":"json_object"}，自动去掉该参数重试一次。
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

from config import get_llm_config, llm_timeout


class LLMError(RuntimeError):
    """LLM 调用失败（中文短消息，可直接写进失败原因）。"""


@dataclass
class Usage:
    calls: int = 0
    retries: int = 0
    failures: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


def parse_json_loose(text: Any) -> Any:
    """尽量从模型输出中取 JSON：去 ``` 围栏 → 直接解析 → 截取首尾括号再解析。"""
    if not isinstance(text, str):
        return None
    s = text.strip()
    if not s:
        return None
    s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
    s = re.sub(r"\s*```$", "", s).strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        i, j = s.find(open_ch), s.rfind(close_ch)
        if i != -1 and j > i:
            try:
                return json.loads(s[i : j + 1])
            except Exception:
                continue
    return None


def _short_error(err: Exception) -> str:
    """错误短描述：不含堆栈、不含密钥。"""
    text = str(err).replace("\n", " ").strip()
    return f"{type(err).__name__}: {text[:160]}" if text else type(err).__name__


def _retryable(status: Any) -> bool:
    if status is None:
        return True  # 网络错误 / 超时没有 status_code
    try:
        code = int(status)
    except (TypeError, ValueError):
        return True
    return code in (408, 409, 429) or code >= 500


class LLMClient:
    def __init__(
        self,
        config: dict | None = None,
        *,
        max_retries: int = 2,
        timeout: float | None = None,
        backoff: float = 1.0,
    ) -> None:
        cfg = config or get_llm_config()
        if not cfg.get("api_key"):
            raise LLMError("未配置 LLM_API_KEY，无法创建 LLM 客户端")
        self.model: str = cfg.get("model") or "unknown-model"
        self.base_url: str = cfg.get("base_url") or ""
        self.timeout = float(timeout or llm_timeout())
        self.max_retries = max(0, int(max_retries))
        self.backoff = max(0.0, float(backoff))
        self.usage = Usage()
        self._usage_lock = threading.Lock()
        # 阿里云百炼通义千问：显式关闭思考模式，避免思考 token 拖慢响应甚至挤占 max_tokens。
        # 若端点不认识该参数（400 且提到 enable_thinking），自动去掉后重试，不影响其他平台。
        self._disable_thinking = (
            "dashscope.aliyuncs.com" in self.base_url.lower() and "qwen" in self.model.lower()
        )

        from openai import OpenAI  # 延迟导入：规则模式不需要 openai

        self._client = OpenAI(
            api_key=cfg["api_key"],
            base_url=self.base_url or None,
            timeout=self.timeout,
            max_retries=0,  # 重试由本类统一控制
        )

    def complete_json(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> tuple[Any, dict]:
        """调用 chat completions 并解析 JSON；失败抛 LLMError。"""
        json_mode = True
        attempt = 0
        last_err: Exception | None = None

        while attempt <= self.max_retries:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if self._disable_thinking:
                kwargs["extra_body"] = {"enable_thinking": False}

            try:
                resp = self._client.chat.completions.create(**kwargs)
            except Exception as err:  # noqa: BLE001 - 统一分类处理
                status = getattr(err, "status_code", None)
                msg = str(err).lower()
                # 端点不支持 JSON 模式 / enable_thinking：去掉参数立即重试（不计入重试次数）
                if json_mode and status == 400 and "response_format" in msg:
                    json_mode = False
                    with self._usage_lock:
                        self.usage.retries += 1
                    continue
                if self._disable_thinking and status == 400 and "enable_thinking" in msg:
                    self._disable_thinking = False
                    with self._usage_lock:
                        self.usage.retries += 1
                    continue
                last_err = err
                if not _retryable(status):
                    with self._usage_lock:
                        self.usage.failures += 1
                    raise LLMError(_short_error(err)) from err
                attempt += 1
                if attempt > self.max_retries:
                    break
                with self._usage_lock:
                    self.usage.retries += 1
                if self.backoff:
                    time.sleep(min(4.0, self.backoff * attempt))
                continue

            # 调用成功：累计用量（并发批次下加锁，避免计数丢失）
            u = getattr(resp, "usage", None)
            prompt_tokens = int(getattr(u, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(u, "completion_tokens", 0) or 0)
            with self._usage_lock:
                self.usage.calls += 1
                self.usage.prompt_tokens += prompt_tokens
                self.usage.completion_tokens += completion_tokens
            usage_dict = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            }

            choices = getattr(resp, "choices", None) or []
            content = ""
            if choices:
                message = getattr(choices[0], "message", None)
                content = getattr(message, "content", "") or ""
            parsed = parse_json_loose(content)
            if parsed is None:
                last_err = LLMError("模型返回内容不是合法 JSON")
                attempt += 1
                if attempt > self.max_retries:
                    break
                with self._usage_lock:
                    self.usage.retries += 1
                if self.backoff:
                    time.sleep(min(4.0, self.backoff * attempt))
                continue
            return parsed, usage_dict

        with self._usage_lock:
            self.usage.failures += 1
        raise LLMError(_short_error(last_err) if last_err else "LLM 调用失败")
