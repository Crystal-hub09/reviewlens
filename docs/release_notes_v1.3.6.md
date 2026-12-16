# v1.3.6 发布说明 · 大模型调用提速

> 发布日期：2026-12-16 ｜ 基于 v1.3.5

## 一、背景

配置阿里云百炼 `qwen-plus` 后，95 条影视短评的抽取实测耗时 **178.27 秒**（20 条一批串行、每批约 35 秒，进度长时间停在「20/95」），在线体验等待感明显。根因是：串行批次（5 批排队）+ 每批 20 条输出约 5000 token + 单次超时 60 秒（慢响应会触发重试放大耗时）+ 未显式关闭 Qwen 可能默认开启的思考模式。

## 二、改动

### 1. 批次并发（主要提速）
- `config.llm_concurrency()` 读取 `LLM_CONCURRENCY`（环境变量或 `st.secrets`），默认 **4**，范围 1–8。
- `pipeline.run_analysis` 用 `ThreadPoolExecutor` 并发调用各批次，结果按**原批次顺序**合并校验/入库（保证输出顺序确定）；单批异常只记录该批失败原因，不拖垮其他批次，失败条目继续走原有单条重试。
- 进度回调在提交时显示「正在并行调用大模型（N 批 · 每批 ≤M 条 · K 并发 · 已命中缓存 C 条）」，每完成一批刷新「LLM 批量抽取（完成 x/N 批 · 已用 S 秒）」。

### 2. 默认参数调整
- `BATCH_SIZE` 默认 20 → **10**：单批输出约减半、明显更快，进度每 10 条刷新一次（不再「二十条二十条」等）。
- `LLM_TIMEOUT` 默认 60 → **120 秒**：避免合法慢响应被超时中断后重试 2 次放大耗时。
- 两个参数与 `LLM_CONCURRENCY` 均支持在 Streamlit Cloud Secrets 中覆盖，无需改代码。

### 3. 百炼 Qwen 关闭思考模式
- `llm_client.LLMClient`：当 `base_url` 为 `dashscope.aliyuncs.com` 且模型名含 `qwen` 时，请求注入 `extra_body={"enable_thinking": False}`，避免思考 token 拖慢响应或挤占 `max_tokens`；若端点返回 400 且错误信息包含 `enable_thinking`，自动去掉该参数重试（不计入重试次数），不影响其他 OpenAI 兼容平台。
- `Usage` 计数增加线程锁，避免并发批次下 token / 调用次数统计丢失。

## 三、验证

- 新增 3 个单测：`test_llm_client_disables_qwen_thinking_and_falls_back`、`test_run_analysis_parallel_batches_preserve_order_and_overlap`、`test_online_latency_defaults`；**pytest 104 项全绿**。
- `config.BUILD_TAG` 与 `app._BUILD_TAG` 同步升至 `1.3.6`；PRD 升至 v2.8，README 环境变量表与发布清单同步。
