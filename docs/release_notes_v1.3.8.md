# ReviewLens v1.3.8 · 数字核验等价写法修复

发布日期：2026-12-16

## 背景

v1.3.7 上线后，线上真实模型（百炼 `qwen-plus`）生成的洞察摘要一直显示为「规则兜底」，提示：

> LLM 摘要未通过校验（出现输入外的数字：50、70），已回退为规则洞察。

原因：统计 JSON 里的百分比是 `50.0`、`70.0`（保留一位小数），而模型自然写成「负面提及率 50%」「负面率 70%」。原 `find_unverified_numbers` 用**字符串集合**比对，`"50"` 与 `"50.0"` 不相等，同一个数被误判为“编造数字”，导致大模型摘要始终被拒、回退规则版。

## 改动

- `insights.py::find_unverified_numbers` 改为**数值等价比较**：先把统计 JSON 与待检文本里的数字 token 都转成 `float`，允许 `1e-9` 误差内相等（`50` == `50.0`、`27.3` == `27.30`）；`50.5`、`44` 这类真实不一致仍会被拦截。
- 洞察后台任务 key 增加 `_BUILD_TAG` 前缀，避免 Streamlit Cloud 热进程跨版本复用旧任务结果。
- `BUILD_TAG` / `_BUILD_TAG` 升至 `1.3.8`。
- 新增测试 `test_find_unverified_numbers_accepts_equivalent_numeric_notation`：50% / 70% 通过，50.5 / 44 仍被拦截。

## 验证

- 本地 `pytest`：**108 passed**，`compileall` 通过。
- 上一轮（v1.3.7）本地真实浏览器复验：首屏立即出规则版并标注「大模型解读生成中」，约 5.2 秒无刷新自动替换为「大模型生成」；切换情感筛选 0.21 秒出规则版、5.39 秒替换；`pageerror` 为 0。
- 线上复验：确认 v1.3.7 已部署、首屏不再被摘要调用阻塞；同时暴露上述数字核验误判（本版本修复）。

## 文档同步

- `docs/PRD.md` 升至 v3.0
- `README.md`：徽章 108 passed / v1.3.8、状态、亮点、Release 清单、测试计数
- `docs/release_notes_v1.3.8.md`（本文件）

## 发布

- `main` 提交、tag `v1.3.8`、GitHub Release；Streamlit Cloud 自动重部署。
