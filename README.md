# ReviewLens · 口碑透镜

> AI 用户口碑评论洞察工作台 —— 每条结论都能追到原文，每一步 AI 输出都能被校验。

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.50%2B-FF4B4B.svg)](https://streamlit.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-71%20passed-brightgreen.svg)](#测试与评测)
[![Status](https://img.shields.io/badge/status-v1.0-blue.svg)](#开发进度)

> 🎬 **演示视频（约 83 秒，中文字幕）**：[docs/video/reviewlens-demo.mp4](docs/video/reviewlens-demo.mp4)
> ｜ 在线体验：[reviewlens.streamlit.app](https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/)（Streamlit Cloud；当前未配 LLM Key，以示例数据 + 规则降级模式演示）
>
> ![首屏看板](docs/images/01-dashboard.png)
>
> ![首屏滚动预览 GIF](docs/video/reviewlens-preview.gif)
>
> 当前处于 v1.1 交互升级状态（tag `v1.1.0`，在线体验已上线；v1.0.0 为功能基线）：4 个功能区、批量抽取管线、评测、行动中心与 71 个 pytest 均已跑通；看板支持全局筛选联动、图表点击下钻、KPI 卡片跳转、摘要表排序 / 列宽拖拽 / 行内展开、主题 Tab 切换与筛选结果导出；未配置 API Key 时全流程规则降级演示，并如实标注。

## 这是什么

导入一批用户评论（CSV 或内置示例），ReviewLens 自动完成：

1. **数据清洗与治理**：字段映射、HTML/URL 清理、手机号/邮箱打码、去重、清洗报告
2. **AI 结构化抽取**：固定标签体系下的**方面级情感分析**，每条结果带原文证据 `evidence`、置信度 `confidence`、紧急度 `urgency`
3. **核心洞察看板**：情感占比、主题提及排行、情感趋势、负面痛点、环比、异常预警；任意指标可下钻到原文
4. **可追溯与可评测**：60 条人工标注评测集 + 混淆矩阵 + 页面现场抽标 20 条实时算一致率
5. **AI 行动中心**：口碑周报、带确定性优先级分的改进任务清单、客服话术 / 产品需求 / 用户安抚文案，导出完整 Markdown 报告

内置三个场景：**影视短评**（默认）、**电商商品评论**、**APP 用户反馈**，各带一套 12–15 个标签的固定枚举体系。

## 为什么值得看

- **不编数字**：所有统计由 pandas 确定性计算；LLM 只做逐条抽取和基于给定数据的文案生成；周报/话术生成后做**数字核验**，出现输入之外的数字自动重试并回退规则模板。
- **不黑屏**：默认示例数据带预计算结果秒开；没有 API Key 自动切换规则降级模式，并在页面明确标注「规则降级，非大模型结果」。
- **敢公开误差**：附带人工标注评测集 `data/golden_labels.csv`、可复现的评测报告 `docs/eval_report.md`，以及页面上的现场抽标。

## 界面截图

截图与演示视频全部由 `scripts/capture_assets.py` 驱动真实浏览器点击生成（可一条命令重录）。

| 核心看板：四张交互图 + 环比 / 异常预警 | 主题下钻：摘要 → 原评 → 单条证据卡 |
|---|---|
| ![看板图表](docs/images/02-dashboard-charts.png) | ![原文下钻](docs/images/04-drilldown.png) |
| **数据与标签**：上传、字段映射、清洗报告 | **固定标签体系**：43 个标签含定义与正反例 |
| ![数据导入](docs/images/05-data-import.png) | ![标签体系](docs/images/07-taxonomy.png) |
| **溯源质检**：一致率卡 + 混淆矩阵 + 抽检样例 | **现场抽标**：随机 20 条，选人工情感实时算一致率 |
| ![质量校验](docs/images/09-confusion-sample.png) | ![现场抽标](docs/images/10-live-label.png) |
| **AI 行动中心**：一键生成口碑周报 | **痛点话术 + 完整 Markdown 报告导出** |
| ![口碑周报](docs/images/12-weekly-report.png) | ![话术与报告](docs/images/14-report-preview.png) |
| **全局筛选联动**：点环形图「负向」→ 命中 17/66 + 筛选标签，图表与表格同步过滤 | **表格交互**：按负面数排序 + 行内展开原文片段（带复制按钮） |
| ![筛选联动](docs/images/15-dashboard-filtered.png) | ![表格交互](docs/images/16-summary-table-interaction.png) |

> 截图环境：本机未配置 LLM Key，页面按**规则降级模式**运行并如实标注；配置 Key 后同一套界面与流程展示大模型结果。
> 更多静帧见 `docs/images/`（`01-dashboard`、`03-dashboard-full`、`04-drilldown`、`06-clean-report`、`08-quality-eval`、`10-live-label`、`11-actions-top`、`13-action-copy`）。

## 功能清单

| 功能区 | 内容 |
|---|---|
| **核心看板**（默认） | 4 张可点击 KPI 卡片（点击平滑滚动并高亮对应模块）+ 效率对比条 + 可关闭的系统提示条 + **全局筛选条**（情感分段筛选 / 主题下拉 / 筛选标签可单个或全部清除 / 命中计数 / 导出 CSV·Excel）+ 环比与异常预警（空状态弱化）+ 四张 Plotly 交互图（环形图点图例筛选情感、主题与痛点条形点击筛选主题、趋势双轴图实线 + 虚线面积、统一 Tooltip、选中高亮）+ 高频观点摘要表（表头排序 / 列宽拖拽 / 行内展开原文）+ 原文依据横向主题 Tab（逐主题分页、仅看负面、逐条复制原文） |
| **数据与标签** | 导航右侧全局「导入我的数据」按钮一键进入；四步导入提示（上传 → 映射 → 清洗 → 开始分析）、可见的上传控件标签、CSV 上传（UTF-8 / GB18030 自动识别）、「下载 CSV 模板」（5 个标准列 + 3 行示例）、示例数据加载、字段映射、清洗报告（每步过滤条数 / 时间范围 / 越界提示）、开始分析（进度条 + 已处理 X / 共 Y + 失败数）、固定标签体系查看与下载 |
| **溯源质检** | 按主题 / 情感 / 低置信度筛选原评；质量卡（抽检条数、情感一致率、主题完全一致率、低置信度占比、失败跳过率）；混淆矩阵；抽检对比表；`st.data_editor` 现场抽标 20 条实时算一致率；评论级 / 方面级 / 失败记录 CSV 导出 |
| **AI 行动中心** | 口碑周报（4 段结构，可复制 Markdown 源码）；改进任务清单（按 `priority_score` 降序，状态可改并持久化到 SQLite，导出 CSV）；痛点内容生成（客服回复话术 / 产品优化需求描述 / 用户安抚文案，带引用评论 ID）；完整 Markdown 报告导出（含数据附录） |
| **全局配置** | 左侧栏：情感粒度（三分类 / 二分类）、主题展示数量（TOP5 / 10 / 20，只做展示截断不重跑 LLM）、口径说明（折叠分组）；侧栏可折叠（右上角按钮收起，释放主区宽度）；顶栏：场景预设、数据来源与运行模式徽标、导出报告 |

## 交互与前端工程亮点（v1.1）

Streamlit 原生交互有限，本项目的看板交互层是专门做的「在 Streamlit 上补前端能力」的工程实践，面试时可重点讲：

- **全局筛选联动**：点击环形图下方图例或主题 / 痛点条形 → 写入筛选状态并重跑 → 命中评论范围、主题排行、负面痛点、摘要表、原文 Tab 与分页全部同步；筛选标签可单个或全部清除；情感筛选下按范围重算派生指标并按 key 缓存。
- **数据可点击下钻**：KPI 卡片点击 → `scrollIntoView` 平滑滚动 + 高亮动画（`rl-flash`）；摘要表行点击 → 内联展开原文片段；主题 Tab 切换后分页浏览评论。
- **图表标准化**：所有图统一字体、hover 模板与主题色；双轴图「条数实线 / 负面率虚线 + 半透明面积」区分量纲；点击选中高亮、其余降低透明度；legend 点击显隐系列。
- **表格增强**：表头点击排序（提及次数 / 负面数）、拖拽列宽、行 hover 高亮、行内展开，均由零依赖原生 JS 完成。
- **零高 iframe 桥接**：Streamlit 自定义组件 iframe 无法触达父页面，`ui.py` 用 1px 高的同源 `st.iframe` 注入一段事件委托脚本到 `window.parent.document`（复制原文、滚动高亮、表格排序 / 展开 / 拖拽、1280px 以下自动收起侧栏），iframe 容器用 CSS 隐藏、不占布局。
- **响应式与密度**：1366×768 无横向滚动；1280px 以下图表 2×2 自动纵向堆叠、KPI 2 列、首次进入自动收起侧栏。
- **安全**：所有模型与用户文本经 `ui.esc()` 转义；证据高亮先转义再按片段长度倒序包裹 `<mark>`，不会注入原始 HTML。

## 架构与数据流

```mermaid
flowchart LR
    A[CSV / 示例数据] --> B[cleaning.py<br/>映射·清洗·脱敏·去重]
    B --> C[pipeline.py<br/>分批抽取·缓存·重试·跳过]
    C <--> D[llm_client.py<br/>OpenAI 兼容 JSON 模式]
    C -. 无 Key/失败 .-> E[fallback.py<br/>规则降级引擎]
    C --> F[(storage.py<br/>SQLite 缓存 / runs / 任务状态)]
    C --> G[payload.json<br/>reviews + aspects + meta]
    G --> H[analytics.py<br/>KPI·主题·趋势·环比·异常·优先级分]
    G --> I[evaluation.py<br/>一致率·混淆矩阵·现场抽标]
    G --> J[insights.py<br/>摘要·周报·任务·话术]
    H --> K[app.py<br/>4 个功能区]
    I --> K
    J --> K
    H --> L[export.py<br/>CSV / Excel / Markdown 报告]
    K <--> U[ui.py<br/>样式 · HTML 卡片 · 表格 / 复制 / 滚动交互]
```

**模块职责**

| 文件 | 职责 |
|---|---|
| `app.py` | Streamlit 页面状态与布局组合，不写业务计算（看板筛选状态、图表配置、四页渲染） |
| `ui.py` | 展示层：全局 CSS 设计令牌、HTML 片段（KPI 卡 / 筛选 / 摘要表 / 评论卡 / 空状态）、父页面交互脚本注入、HTML 转义与证据高亮 |
| `config.py` | 读取 `.env` / `st.secrets`、路径、场景与标签读取 |
| `cleaning.py` | CSV 解析、字段映射猜测、文本清洗、PII 打码、去重、清洗报告 |
| `schema.py` | Pydantic v2 结果契约与规范化（枚举校验、evidence 子串校验、截断） |
| `prompts.py` | 全部 Prompt 模板（抽取 / 摘要 / 周报 / 行动文案）+ `PROMPT_VERSION` |
| `llm_client.py` | OpenAI 兼容客户端：JSON 模式、超时重试、宽松 JSON 解析、用量统计 |
| `fallback.py` | 规则降级引擎：情感词典 + 否定识别 + 每场景标签关键词 |
| `pipeline.py` | 批量抽取管线：缓存 → 分批 → 校验 → 单条重试 1 次 → 失败跳过 → 落库 |
| `storage.py` | SQLite（`runs / reviews / aspects / cache / task_status`），不可写时自动降级为内存 |
| `analytics.py` | 指标聚合：KPI、主题/痛点、趋势、环比、异常检测、优先级分、提效倍数 |
| `evaluation.py` | 人工评测集评测、混淆矩阵、现场抽标计算 |
| `insights.py` | 主题摘要、周报、任务清单、痛点文案（LLM + 规则模板兜底 + 数字核验） |
| `export.py` | CSV（UTF-8-SIG）、Excel（openpyxl 两 sheet：筛选结果 / 筛选说明）与完整 Markdown 报告 |
| `scripts/` | `gen_demo_data.py` 生成示例数据；`precompute_demo.py` 生成预计算结果；`eval_report.py` 生成评测报告；`capture_assets.py` 自动生成截图与演示视频（仅素材生成用，运行项目不需要 playwright） |

## 关键设计

### 1. 固定标签体系（跨期口径稳定）

每个场景 12–15 个标签，按组组织，每个标签带定义与正反例（`config/taxonomy.json`），Prompt 只允许模型从枚举中选择。解决「物流慢 / 快递慢 / 配送慢」被拆成多个主题导致柱状图碎裂的问题；TOP5/10/20 仅做展示截断。

### 2. 证据链

每条评论输出：`overall_sentiment`、`confidence`、`aspects[{aspect, sentiment, evidence, confidence, urgency}]`、`summary`。
`evidence` 必须是清洗后原文的连续子串（代码校验，不满足则 `confidence = min(confidence, 0.3)`）；看板、任务、话术、报告里的每个数字和结论都能下钻到 `comment_id` 与原文片段。

### 3. 数字先算、LLM 只写文案

- 所有 KPI / 图表 / 环比 / 异常 / 优先级分由 `analytics.py` 计算；
- 周报 / 话术 / 需求的 Prompt 只喂必要统计与代表原文，明确「不得编造数字与评论」；
- 生成后做**数字核验**：文案中出现的数字必须能在输入统计 JSON 中找到，否则重试一次，仍不通过则回退确定性模板。

### 4. 口径表（实现与页面说明一致）

| 指标 | 定义 / 公式 | 边界 |
|---|---|---|
| 有效评论数 N | 成功完成抽取的评论条数 | 失败跳过的不计入 |
| 好评率 | 正向条数 / N | 中性不计入分子；二分类模式：好评 = 正向 + 中性，差评 = 负向 |
| 主题提及数 | 提及该主题的**去重**评论条数 | 同一评论多次提及算 1 条 |
| 负面痛点条数 | 该主题 `sentiment=negative` 的去重评论条数 | 痛点排序依据 |
| 负面提及率 | 负面条数 / 主题提及数 | hover 与卡片说明 |
| 环比 | 按时间排序后，后 50% 时段 vs 前 50% 时段（各 ≥ 30 条才计算） | 否则显示「样本不足」及原因 |
| 异常检测 | 按日负面率 vs 基线（[当日-28 天, 当日-7 天] 的日均值与标准差）；z ≥ 2 且绝对升幅 ≥ 10pp 且当日样本 ≥ 5 → 预警 | 时间跨度 < 14 天跳过 |
| `priority_score` | 负面最高紧急度权重（高 100 / 中 50 / 低 10）+ min(负面条数, 10) × 4 + 负面提及率 × 20，四舍五入取整 | P0 ≥ 110，P1 ≥ 70，其余 P2 |
| 提效倍数 | (N × 30 秒) / 实际耗时（点击开始到抽取结束，含重试） | 页面注明「按每条 30 秒估算」 |
| 情感一致率 | AI 整体情感与人工标注一致的条数 / 已标注条数 | 仅统计有人工标签的样本 |
| 主题完全一致率 / 主题命中率 | 集合完全相同的条数 / 已标注条数；人工主题被 AI 覆盖的比例 | — |
| 低置信度占比 | `confidence < 0.6` 的有效评论 / N | 规则模式置信度上限 0.5 |

### 5. 永不黑屏的降级设计

| 故障 | 行为 |
|---|---|
| 未配置 `LLM_API_KEY` | 自动走 `fallback.py` 规则引擎；页面黄色提示条标注「规则降级模式，非大模型结果」；置信度 ≤ 0.5 |
| LLM 整批调用失败 | 该批降级为逐条调用；单条失败重试 1 次，仍失败记入 `failed`（含中文原因）并跳过，不阻塞其余评论 |
| LLM 全部评论均失败（Key 无效 / 断网） | 自动整体切换规则引擎并展示结果，页面红色提示「大模型调用全部失败，已切换规则降级」 |
| 模型返回非法 JSON / 结构不合规 | 宽松解析（去围栏 / 截取括号）→ Pydantic 校验 → 进入单条重试队列 → 仍失败跳过 |
| SQLite 不可写 | 自动退化为进程内内存存储，缓存 / 历史对比 / 任务状态功能保留 |
| 预计算示例文件缺失 | 首屏即时用规则引擎跑一遍兜底 |
| 缺少时间字段 | 自动隐藏趋势图，环比与异常检测跳过并说明原因 |
| 文案出现输入之外的数字 | 周报重试一次后回退模板；话术直接回退模板 |

## 测试与评测

### 自动化测试（71 个用例，全部离线，不访问网络）

```bash
python -m pytest -q
# 71 passed
```

覆盖：清洗与脱敏、CSV 编码、字段猜测；Pydantic 校验（未知标签丢弃、证据降级、截断、中文别名）；JSON 宽松解析；规则引擎（证据子串、否定识别、无评分词典兜底）；管线（缓存命中、单条重试、批次失败降级、全部失败不崩）；存储降级；指标口径（好评率两种模式、去重计数、优先级公式、异常检测、环比门槛、提效倍数）；评测与现场抽标；文案生成（防幻觉数字核验与回退）；导出（BOM、列、Excel 两 sheet、报告章节）；展示层 `ui.py`（HTML 转义、证据高亮、摘要表排序 / 拖拽 / 展开标记、KPI 跳转属性、评论卡复制按钮、空状态）；以及 9 个 AppTest 页面主链路（默认看板、四图、全局筛选联动与清除、提示条关闭与复现、导航四页、开始分析自动跳转、参数切换、周报生成）。

### 人工评测集结果（可复现）

- 评测集：`data/golden_labels.csv` —— 60 条影视短评示例数据，**单标注者按语义逐条标注**（评分定义情感 + 固定枚举标签）
- 待评结果：`data/demo/movie_result.json` —— **当前为规则降级引擎生成**（本机未配置 LLM Key）
- 复现：`python scripts/eval_report.py` → 生成 `docs/eval_report.md`

| 指标 | 结果 | 明细 |
|---|---|---|
| 抽样条数 | 60 | 全部对齐，0 条缺失 |
| 情感一致率 | **96.7%** | 58 / 60（2 条未评分评论规则词典未识别出正向） |
| 主题完全一致率 | **78.3%** | 47 / 60 |
| 主题命中率 | **97.1%** | 人工主题被 AI 覆盖的比例 |
| 低置信度占比（<0.6） | 100% | 规则模式置信度上限 0.5，属预期 |
| 抽取失败跳过 | 0 条 | — |

混淆矩阵（行 = 人工，列 = AI）：

| 人工 \ AI | AI·正向 | AI·中性 | AI·负向 |
|---|---|---|---|
| 正向 | 30 | 2 | 0 |
| 中性 | 0 | 12 | 0 |
| 负向 | 0 | 0 | 16 |

> 说明：以上数字是**规则降级引擎（不调用大模型）**的下限表现。配置 `LLM_API_KEY` 后执行
> `python scripts/precompute_demo.py --scenario movie --force && python scripts/eval_report.py`，即可用大模型结果重跑同一评测并更新本表。

### 已知局限（如实声明）

- 评测集为**单标注者、60 条、基于合成示例数据**，不代表真实业务分布；主题一致率按集合严格比较，温和归类差异会被计为不一致。
- LLM 逐条抽取存在误判；`confidence` 是模型自评（规则模式固定 ≤0.5），未经概率校准，不能当统计置信度。
- 固定标签枚举保证跨期一致，但跨场景不可直接比较；新场景需先扩展 `config/taxonomy.json`。
- 规则降级模式仅保证无 Key 时可完整演示，不应当作正式分析结论。
- 示例数据为**合成数据**，不来自任何真实平台或用户。

## 与开源项目的区别

做选题前调研了 GitHub 同类项目，仅借鉴思路、未复制代码：

| 项目 | 它做了什么 | 本项目的差异 / 借鉴点 |
|---|---|---|
| [mivlabs/review-insight-ai](https://github.com/mivlabs/review-insight-ai) | CSV→pandas→LLM→SQLite→Streamlit+Plotly 的评论分析看板 | 技术栈相近，但无溯源、评测与行动产出；借鉴了业务价值写法与测试意识 |
| [mertcaralan/ai-review-analysis-pipeline](https://github.com/mertcaralan/ai-review-analysis-pipeline) | FastAPI+Streamlit 的评论 BI 管道，带优先级评分与 Pydantic 校验 | 借鉴「确定性优先级评分」思路，扩展为可解释的 `priority_score` 公式 |
| [JiMeng888/hotel-opinion-analysis](https://github.com/JiMeng888/hotel-opinion-analysis) | 酒店舆情全链路（采集/预警/改进闭环/日周月报），重架构 | 借鉴「改进闭环 + 如实说明」的 README 写法；本项目保持单机轻栈、5 天可完成 |
| [shaosoyuan/app-review-insights](https://github.com/shaosoyuan/app-review-insights) | App 评论→发现→PRD，证据引用与防幻觉 Prompt | 借鉴「证据引用 + 降级模式」；本项目把证据链落到方面级 `evidence` 与 `comment_id` |
| [liangdabiao/easy-amazon-voc](https://github.com/liangdabiao/easy-amazon-voc) | CSV 上传→标签体系→逐条打标→导出 | 借鉴「标签体系先行」；本项目改为固定枚举 + 定义 + 正反例注入 Prompt |
| [siqi0719/review-analysis-agent](https://github.com/siqi0719/review-analysis-agent) | SQL + LLM 的评论分析 Agent | 采纳其核心原则「数字先算好，大模型只写结论和建议」 |
| 高星舆情系统（TrendRadar、BettaFish、思通舆情等） | 全网采集、热榜监控、实时推送 | 赛道不同：本项目不做爬虫与监控，聚焦**可解释、可追溯、可评测的评论洞察闭环** |

## AI 协作记录（vibe coding）

本项目按 vibe coding 工作流完成，诚实记录如下：

- **协作方式**：需求拆解、PRD、模块实现、测试与调试由 AI 编程工具（WorkBuddy）协作完成；项目所有者负责方向选择、口径拍板与验收。每次只让 AI 改一个模块，改完立即运行测试与页面冒烟验证。
- **任务拆解**：按 5 天拆分（数据层 → 抽取管线 → 看板 → 质检与行动 → 测试/文档），每天都有可运行验收点；PRD 是唯一口径来源，偏离前先改 PRD。
- **开发中真实修过的问题**：
  1. Streamlit 1.68 弃用 `use_container_width` → 全部改为 `width="stretch"`，`requirements.txt` 要求 `streamlit>=1.50`；
  2. `st.session_state.nav` 在导航控件实例化后不可写入 → 改用 `_go_nav` 中转键，在下一轮渲染控件创建前生效；
  3. 规则引擎否定窗口只有 3 个字，导致「配角也没有一个出戏的」被判成负面 → 放宽到 4 字 + 排除「不过 / 不错 / 不少」等非否定词；
  4. 评测报告脚本依赖 `tabulate`（`to_markdown`）导致缺依赖报错 → 自写不依赖第三方库的 Markdown 表格；
  5. AppTest 里 `selectbox` 的整数选项在状态回放时序列化为字符串导致 `ValueError` → 主题展示数量改为字符串选项 + `format_func`；
  6. `st.components.v1.html` 在 Streamlit 1.68 已标记弃用 → 改用 `st.iframe(height=1)` 注入同源脚本（`height=0` 会被判非法），并用 CSS 隐藏 iframe 容器；
  7. 卡片内 `#####` 标题的容器高度被 flex 压缩为 3px，导致标题与下方说明重叠 → 为标题容器设置 `min-height` 并固定 h1 容器高度；顶栏默认白色遮住页面标题 → 顶栏改为透明背景 + 透传点击。
- **如何验证 AI 产出**：71 个 pytest（含 9 个 AppTest 页面交互测试 + `ui.py` 展示层单测）；`scripts/precompute_demo.py` 每次生成后自动断言「标签必须在枚举内」「证据必须是原文子串」；`scripts/eval_report.py` 可复现评测数字。

## 快速开始

```bash
git clone <repo-url> reviewlens && cd reviewlens
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env      # 填入 LLM_API_KEY（不填也能以示例/规则降级模式完整运行）
python -m streamlit run app.py
```

> 本机实测（2026-12-15）：Python 3.13 / streamlit 1.68.0 / pandas 3.1.2 / plotly 7.2.0 / pydantic 2.14.4 / openai 3.69.1 / pytest 9.2.0。
> 若官方 PyPI 较慢，可换镜像：`pip install -r requirements.txt -i https://mirrors.cloud.tencent.com/pypi/simple`。

### 环境变量（`.env` 或 Streamlit Secrets）

| 变量 | 说明 | 默认 |
|---|---|---|
| `LLM_API_KEY` | OpenAI 兼容接口密钥；为空则走规则降级模式 | 空 |
| `LLM_BASE_URL` | 接口地址，DeepSeek：`https://api.deepseek.com/v1`；通义：`https://dashscope.aliyuncs.com/compatible-mode/v1` | DeepSeek |
| `LLM_MODEL` | 模型名，如 `deepseek-chat` / `qwen-plus` | `deepseek-chat` |
| `BATCH_SIZE` | 每批评论数（1–50） | 20 |
| `LLM_TIMEOUT` | 单次调用超时秒数 | 60 |

### 部署到 Streamlit Community Cloud

1. 把仓库推到 GitHub（确认 `.env`、`.streamlit/secrets.toml`、`data/app.db` 都未被提交）；
2. 在 share.streamlit.io 新建应用，入口选 `app.py`；
3. 在应用 Settings → Secrets 中填入（TOML 格式）：

```toml
LLM_API_KEY = "sk-..."
LLM_BASE_URL = "https://api.deepseek.com/v1"
LLM_MODEL = "deepseek-chat"
```

4. 不填 Secrets 也能打开：页面会以预计算示例 + 规则降级模式完整演示。

### 演示素材（已生成，可重录）

- 演示视频：[docs/video/reviewlens-demo.mp4](docs/video/reviewlens-demo.mp4)（83 秒，1280×720，H.264，底部中文字幕条，`timings.json` 记录时长；脚本真实点击：图例筛选 → 清除筛选 → KPI 跳转高亮 → 摘要表行内展开 → 原文 Tab 分页 → 场景切换 → 开始分析 → 质检 → 行动中心 → 报告导出）；预览 GIF：[docs/video/reviewlens-preview.gif](docs/video/reviewlens-preview.gif)（首屏 6 秒，约 1.4 MB）。
- 静帧截图：`docs/images/01-dashboard.png` ~ `16-summary-table-interaction.png`（16 张，1440×900，其中 `03-dashboard-full.png` 为全页长图）。
- 一键重录（需要本机有 Edge；先启动服务，再执行）：

```bash
python -m streamlit run app.py --server.headless true --server.port 8512
pip install playwright imageio-ffmpeg -i https://mirrors.cloud.tencent.com/pypi/simple
python scripts/capture_assets.py --url http://localhost:8512 --mode all   # shots / video / all
```

脚本会真实点击导航、切换场景预设、点击「开始分析」、展开混淆矩阵与现场抽标、生成周报与客服话术，并对场景切换做「结果指标校验 + 重试」，保证视频里的数字与页面一致；看板段还会真实点击环形图图例筛选、清除筛选、KPI 跳转与摘要表行内展开。

### 首次推送到 GitHub（需你登录账号）

> 本机当前没有 GitHub 登录凭据（`github.com` 主站不可达、无 `gh` CLI、凭据管理器无账号），因此推送、在线部署与 GitHub Actions 首次运行需要你在自己登录的终端里完成。
> 当前提交作者取自 `~/.gitconfig`（`magic-flow`），如需提交归到你的 GitHub 账号，先改为自己的名字与邮箱。

```bash
cd D:\WorkBuddy\reviewlens
git config user.name "你的名字"
git config user.email "你的 GitHub 邮箱"
# 1) 在 GitHub 网页新建空仓库 reviewlens（不要勾选 README / .gitignore / License）
git remote add origin https://github.com/<你的用户名>/reviewlens.git
git push -u origin main --tags          # 含本地 tag v1.0.0
# 2) 在仓库 About 填写简介与 Topics（见下一节）
# 3) 在 Actions 页确认 CI 变绿；在 Releases 用 docs/release_notes_v1.0.0.md 创建 v1.0.0 Release
```

若希望前 5 次提交也改为你的作者信息（仓库尚未推送，可安全重写）：

```bash
git rebase --root --exec "git commit --amend --no-edit --reset-author"
git tag -fa v1.0.0 -m "ReviewLens v1.0.0（AI 口碑评论洞察工作台）"
git push -u origin main --tags --force
```

### 部署与演示（状态清单）

- [x] 60–90 秒演示视频（带中文字幕）：`docs/video/reviewlens-demo.mp4`（83.0 秒，7.2 MB）
- [x] 首屏截图、全页长图与预览 GIF 入 `docs/images/`、`docs/video/`
- [x] README 内嵌截图与视频入口；Release Notes 草稿 `docs/release_notes_v1.0.0.md`
- [x] 本地已打 tag `v1.0.0`（推送后生效）
- [x] 推送 GitHub，并在仓库 About 填写简介与 Topics：`streamlit`, `llm`, `prompt-engineering`, `sentiment-analysis`, `aspect-based-sentiment`, `data-analysis`, `ai-application`, `python` 等
- [x] Streamlit Cloud 部署并回填在线体验链接到本 README 顶部：https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/
- [x] GitHub Actions CI 通过（`.github/workflows/ci.yml`：安装依赖 + `pytest`）
- [x] Release v1.0.0 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.0.0

## 目录结构

```
reviewlens/
├─ app.py                    # Streamlit 入口（4 个功能区）
├─ ui.py                     # 展示层：全局样式、HTML 卡片、父页面交互脚本
├─ config.py                 # 环境变量 / secrets / 场景与标签读取
├─ cleaning.py               # CSV 解析、字段映射、清洗、脱敏、去重、清洗报告
├─ schema.py                 # Pydantic 结果契约与规范化校验
├─ prompts.py                # 全部 Prompt 模板与版本
├─ llm_client.py             # OpenAI 兼容客户端（JSON 模式 / 重试 / 用量）
├─ fallback.py               # 规则降级引擎
├─ pipeline.py               # 批量抽取管线（缓存 / 重试 / 跳过 / 进度回调）
├─ storage.py                # SQLite + 内存降级
├─ analytics.py              # 指标聚合（KPI / 主题 / 趋势 / 环比 / 异常 / 优先级分）
├─ evaluation.py             # 一致率 / 混淆矩阵 / 现场抽标
├─ insights.py               # 摘要 / 周报 / 任务 / 话术（LLM + 模板兜底 + 数字核验）
├─ export.py                 # CSV / Excel（openpyxl）与完整 Markdown 报告
├─ config/
│  ├─ taxonomy.json          # 3 个场景固定标签体系（43 个标签）
│  └─ scenario.json          # 场景名、示例数据与结果路径、字段映射
├─ data/
│  ├─ demo/                  # 3 套合成示例 CSV + 对应预计算 result.json
│  ├─ golden_labels.csv      # 60 条影视短评人工标注评测集
│  └─ app.db                 # 运行期生成（已在 .gitignore 中）
├─ scripts/
│  ├─ gen_demo_data.py       # 可复现生成 3 套合成示例数据
│  ├─ precompute_demo.py     # 生成预计算结果（有 Key 走 LLM，无 Key 走规则）
│  ├─ eval_report.py         # 生成 docs/eval_report.md
│  └─ capture_assets.py      # 用 Playwright + 本机 Edge 自动生成截图与演示视频
├─ docs/
│  ├─ PRD.md                 # 产品需求、口径、Prompt 设计、排期（唯一口径来源）
│  ├─ eval_report.md         # 可复现评测报告
│  ├─ release_notes_v1.0.0.md / release_notes_v1.1.0.md # Release Notes
│  ├─ images/                # 16 张界面截图（1440×900，含全页长图与 2 张交互演示）
│  └─ video/                 # reviewlens-demo.mp4（83s，H.264）、reviewlens-preview.gif、timings.json
├─ tests/                    # 71 个 pytest 用例（离线）
├─ .github/workflows/ci.yml  # GitHub Actions：安装依赖 + pytest
├─ .streamlit/config.toml    # 基础主题配置
├─ requirements.txt / .env.example / .gitignore / LICENSE / README.md
```

## 开发进度

- [x] **Day 1** 仓库脚手架与 PRD v2.0；3 场景固定标签体系（43 个标签）；3 套合成示例数据；数据导入、字段映射、清洗报告
- [x] **Day 2** 抽取管线（Pydantic 校验 / 单条重试 / 失败跳过 / SQLite 缓存与内存降级）、规则降级引擎、3 套预计算示例结果
- [x] **Day 3** 核心看板（KPI / 环比 / 异常预警 / 四图 / 观点摘要 / 原文下钻 / 参数切换）
- [x] **Day 4** 溯源质检（60 条评测集 / 混淆矩阵 / 现场抽标 / CSV 导出）与 AI 行动中心（周报 / 任务 / 话术 / 报告导出）
- [x] **Day 5** 62 个 pytest（含页面主链路）+ 评测报告脚本 + README 定稿 + CI 配置
- [x] **素材** 自动截图 16 张 + 带字幕演示视频 + 预览 GIF + Release Notes；本地 tag `v1.0.0`
- [x] 发布：推送 GitHub（CI 通过）、About/Topics、Release v1.0.0、Streamlit Cloud 在线体验上线
- [x] **v1.1 交互升级** 侧栏可折叠与分组、Tab 化导航与切换过渡、可关闭提示条、全局筛选联动（环形图图例 / 条形点击 / 筛选标签）、KPI 卡片跳转高亮、统一 Tooltip 与双轴图虚实区分、摘要表排序 / 列宽拖拽 / 行内展开、原文主题 Tab 与分页复制、筛选结果 CSV / Excel 导出、空状态与 1280px 响应式；新增 `ui.py` 与 9 个测试（共 71 个）

## 路线图（暂不做 / Backlog）

共现 lift 关系图、AI 起草标签体系、对话式问数（只读 SQL）、PDF / Word 报告、多平台采集、图像 / 视频水印溯源、多用户与权限、定时任务与推送。

## 数据与合规

- 示例数据为**合成数据**，仅用于演示；`golden_labels.csv` 为基于示例数据的人工标注，供评测复现。
- 不做爬虫、不采集真实用户数据；上传数据仅在本机会话与 `data/app.db`（已 gitignore）中处理，手机号 / 邮箱在清洗阶段打码。
- 参考的开源项目仅借鉴思路，未复制其代码；本项目采用 MIT 许可。

## License

[MIT](LICENSE)
