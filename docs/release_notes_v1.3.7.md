# ReviewLens v1.3.7 · 洞察摘要异步生成（首屏零等待）

发布日期：2026-12-16

## 背景

v1.3.6 提速后，命中缓存的 95 条评论数据管线本身只需 0.01 秒（页面提示「耗时 0.01 秒」可证），但点击「开始分析」或首次打开看板后仍会停在旧页面约 20 秒才出结果。排查确认瓶颈不在抽取管线，而在看板首屏的 **L1 智能舆情洞察摘要**：`_get_insight_brief` 在渲染前同步调用 `generate_insight_brief`（大模型 JSON 生成），耗时约 20 秒；首屏、切换任意筛选条件时都会阻塞整页渲染。

## 改动

- **后台生成**：`insights.py` 新增线程安全的 `AsyncBriefRunner`（`start / poll`），同一 key 只启动一个任务，并发上限 4，完成结果保留 15 分钟，后台异常记录为错误并由主线程回退规则版。
- **首屏不阻塞**：`app.py::_get_insight_brief` 改为
  - 无 Key：仍即时返回规则版并写入会话缓存；
  - 有 Key：立即返回规则版并标记 `_pending=True`，同时把大模型调用提交给后台线程（客户端在主线程构建后传入）。
- **自动替换**：新增 `st.fragment(run_every=1.2)` 轮询片段 `_insight_brief_pending_fragment`。生成期间每 1.2 秒检查一次任务状态；完成后写入会话缓存并 `st.rerun(scope="app")` 整页刷新为大模型版，此时 `_pending` 消失、轮询停止。生成失败时显示带原因的规则兜底提示。
- **卡片状态标注**：`ui.py::insight_brief_html` 在 `_pending` 时显示「规则引擎 · 大模型解读生成中」呼吸点胶囊与说明「首屏先展示规则引擎结果，大模型版生成后会自动替换（无需刷新页面）」，完成后切回「大模型生成」。
- **运行模式文案修正**：已配置 Key 但展示示例预计算（规则结果）时，顶部运行模式由「规则降级（无 Key）」改为「示例预计算（规则结果）」，避免与侧边栏「LLM 已配置」自相矛盾；大模型调用全部失败时单独显示「规则兜底（大模型调用失败）」。
- `BUILD_TAG` / `_BUILD_TAG` 升至 `1.3.7`，触发 Streamlit Cloud 热进程重导入全部本地模块。

## 测试

- 新增 3 项用例（共 **107 passed**）：
  - `test_async_brief_runner_offloads_and_caps_concurrency`：`start` 立即返回（<0.2s）、同 key 不重复、并发上限生效、后台结果可取回、后台异常记录为错误；
  - `test_insight_brief_html_pending_marker`：生成中标记 / 呼吸胶囊 / 自动替换说明，完成态不含「生成中」；
  - `test_app_insight_brief_first_paint_is_not_blocked`：真实 AppTest 下配置 Key + 阻塞 10 秒的假摘要函数，首屏仍立即返回规则版 + 生成中标记；放行后重跑自动变为「大模型生成」。
- 本地真实浏览器复验（Streamlit + Edge + 本地 mock LLM 延迟 4 秒）：首屏即出现规则版卡片并标注「大模型解读生成中」，约 5.2 秒后无刷新自动替换为「大模型生成」；切换情感筛选后 0.21 秒出规则版、5.39 秒完成替换；`pageerror` 为 0。
- `compileall` 通过。

## 文档同步

- `docs/PRD.md` 升至 v2.9（新增 v1.3.7 说明、用例数 107、发布清单）
- `README.md`：徽章 107 passed / v1.3.7、当前状态、亮点条目、Release 清单、目录与测试说明
- `docs/release_notes_v1.3.7.md`（本文件）

## 发布

- `main` 提交、tag `v1.3.7`、GitHub Release；Streamlit Cloud 绑定 `main` 自动重部署。
