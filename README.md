# ReviewLens · 口碑透镜

> AI 用户口碑评论洞察工作台 —— 每条结论都能追到原文，每一步 AI 输出都能被校验。

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.50%2B-FF4B4B.svg)](https://streamlit.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-108%20passed-brightgreen.svg)](#测试与评测)
[![Status](https://img.shields.io/badge/status-v1.3.8-blue.svg)](#开发进度)

> 🎬 **演示视频（约 81 秒，中文字幕）**：[docs/video/reviewlens-demo.mp4（v1.3.3 重录，89.5 秒，含示例数据状态条与 99 条口径）](docs/video/reviewlens-demo.mp4)
> ｜ 在线体验：[reviewlens.streamlit.app](https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/)（Streamlit Cloud；当前未配 LLM Key，以示例数据 + 规则降级模式演示）
>
> ![首屏看板](docs/images/01-dashboard.png)
>
> ![首屏滚动预览 GIF](docs/video/reviewlens-preview.gif)
>
> **案例复盘（2 分钟）**：[docs/CASE_STUDY.md](docs/CASE_STUDY.md) —— 「44.4% 的好评率，50% 的负面率，96 分的优先级」：钩子 → 执行摘要 → 图配数据事实/业务含义 → 口径与验收 → 局限 → AI 参与说明；想深究直接点在线看板。
>
> 当前处于 v1.3.8 数字核验等价写法修复状态（v1.3.8 已发布为 tag `v1.3.8`，在线体验已上线；v1.3.7 为洞察摘要异步生成，v1.3.6 为大模型调用提速，v1.3.5 为云端热更新缓存自愈修复，v1.3.4 为案例复盘与图表叙事增强，v1.3.3 为示例数据状态条，v1.3.2 为操作条按需吸底，v1.3.1 为导入工作台重构，v1.3 为决策看板升级，v1.2 为分析闭环，v1.1 为交互升级，v1.0 为功能基线）：4 个功能区、批量抽取管线、评测、行动中心与 108 个 pytest 均已跑通；在 v1.3 按 **L1–L5 五级视觉分层**重排看板（洞察摘要 → 全局筛选 → KPI → 图表与周期对比 → 痛点业务优先级 → 摘要表 → 默认折叠的原文明细，洞察摘要并位于筛选条之前）与右侧主题洞察抽屉之上，把「导入数据 → 开始分析」重构为**单屏导入工作台**：拖放上传 → 原地绿色回执 → 字段映射 / 清洗检查自动识别摘要 → 操作条「开始分析」（默认紧随内容，仅内容超出一屏时吸底并避让 Streamlit Cloud 右下角「Manage app」浮钮），并新增「待分析 / 已生效」双状态与切页回顶；未配置 API Key 时全流程规则降级演示，并如实标注。

## 这是什么

导入一批用户评论（CSV / Excel / 直接粘贴文本），ReviewLens 自动完成：

1. **数据清洗与治理**：字段映射、HTML/URL 清理、手机号/邮箱打码、去重、清洗报告
2. **AI 结构化抽取**：固定标签体系下的**方面级情感分析**，每条结果带原文证据 `evidence`、置信度 `confidence`、紧急度 `urgency`
3. **核心洞察看板**：L1 智能洞察摘要（3–5 条业务结论 + 风险告警）、4 张可点击 KPI 卡、情感占比 / 主题提及 / 情感趋势 / 负面痛点四张交互图、**L3 负面痛点业务优先级**（阻断型 > 体验型 > 建议型，附原声与建议动作）、**右侧主题洞察抽屉**、环比、异常预警、**周期对比**；支持情感 / 主题 / **关键词** / **时间范围**组合筛选，任意指标可下钻到原文，原文明细默认折叠只留溯源
4. **可追溯与可评测**：60 条人工标注评测集 + 混淆矩阵 + 页面现场抽标 20 条实时算一致率
5. **人工校准闭环**：逐条修正 AI 误判的情感或主题 → 全局重算并持久化到 SQLite，可撤销、可导出 JSONL 作为 Few-Shot 反馈样本
6. **AI 行动中心**：口碑周报、带确定性优先级分的改进任务清单、客服话术 / 产品需求 / 用户安抚文案，导出完整 Markdown 报告（含周期对比结论）

内置三个场景：**影视短评**（默认）、**电商商品评论**、**APP 用户反馈**，各带一套 12–15 个标签的固定枚举体系。

## 为什么值得看

- **不编数字**：所有统计由 pandas 确定性计算；LLM 只做逐条抽取和基于给定数据的文案生成；周报/话术生成后做**数字核验**，出现输入之外的数字自动重试并回退规则模板。
- **不黑屏**：默认示例数据带预计算结果秒开；没有 API Key 自动切换规则降级模式，并在页面明确标注「规则降级，非大模型结果」。
- **敢公开误差**：附带人工标注评测集 `data/golden_labels.csv`、可复现的评测报告 `docs/eval_report.md`，以及页面上的现场抽标。
- **闭环可校正**：AI 判错时可在「溯源质检」逐条人工校准情感 / 主题，看板与导出立即按校正结果重算；原始 AI 结果与评测基线不被改动，校准样本可导出 JSONL 继续优化 Prompt。

## 界面截图

截图与演示视频全部由 `scripts/capture_assets.py` 驱动真实浏览器点击生成（可一条命令重录）。

| 核心看板：四张交互图 + 环比 / 异常预警 | 主题下钻：摘要 → 原评 → 单条证据卡 |
|---|---|
| ![看板图表](docs/images/02-dashboard-charts.png) | ![原文下钻](docs/images/04-drilldown.png) |
| **数据导入**：单屏工作台 —— 拖放上传 / 自动识别摘要 / 按需吸底的「开始分析」 | **固定标签体系**：43 个标签含定义与正反例 |
| ![数据导入](docs/images/05-data-import.png) | ![标签体系](docs/images/07-taxonomy.png) |
| **溯源质检**：一致性指标 + 混淆矩阵 + 抽检样例 | **现场抽标**：随机 20 条，选人工情感实时算一致率 |
| ![质量校验](docs/images/09-confusion-sample.png) | ![现场抽标](docs/images/10-live-label.png) |
| **AI 行动中心**：一键生成口碑周报 | **痛点话术 + 完整 Markdown 报告导出** |
| ![口碑周报](docs/images/12-weekly-report.png) | ![话术与报告](docs/images/14-report-preview.png) |
| **全局筛选联动**：点环形图「负向」→ 命中 27/99 + 筛选标签，图表与表格同步过滤 | **表格交互**：按负面数排序 + 行内展开原文片段（带复制按钮） |
| ![筛选联动](docs/images/15-dashboard-filtered.png) | ![表格交互](docs/images/16-summary-table-interaction.png) |
| **关键词搜索**：输入「节奏」→ 命中 7/99、筛选标签可单个 × 清除 | **原文高亮**：搜索词蓝色、主题证据黄色，按主题页签分页浏览 |
| ![关键词搜索](docs/images/17-keyword-search.png) | ![关键词高亮](docs/images/18-keyword-highlight.png) |
| **周期对比**：当前期 vs 基准期，自动判定走弱 / 改善 / 持平并列出变化主题 | **人工校准**：修正 AI 误判情感 / 主题 → 全局重算 + 导出 JSONL 样本 |
| ![周期对比](docs/images/19-period-compare.png) | ![人工校准](docs/images/20-manual-calibration.png) |
| **粘贴导入回执态**：每行一条自动编号 `P0001…`，自动识别字段并进入「待分析」 | **清洗明细**：原始 / 有效 / 过滤条数与逐步过滤表、前 20 条预览 |
| ![粘贴导入](docs/images/21-paste-import.png) | ![清洗报告](docs/images/06-clean-report.png) |

> 截图环境：本机未配置 LLM Key，页面按**规则降级模式**运行并如实标注；配置 Key 后同一套界面与流程展示大模型结果。
> 更多静帧见 `docs/images/`：`01-dashboard`、`02-dashboard-charts`、`03-dashboard-full`（全页长图）、`04-drilldown`、`06-clean-report`、`07-taxonomy`、`08-quality-eval`、`10-live-label`、`11-actions-top`、`13-action-copy`。

### v1.3 决策看板（L1–L5）

| 洞察摘要（L1）+ 告警 | 业务优先级列表（L3） | 主题洞察抽屉 |
|---|---|---|
| ![洞察摘要](docs/images/22-insight-priority.png) | ![业务优先级](docs/images/23-priority-list.png) | ![主题抽屉](docs/images/24-topic-drawer.png) |

## 功能清单

| 功能区 | 内容 |
|---|---|
| **核心看板**（默认） | **固定阅读顺序 L1→L5**：**L1 智能舆情洞察摘要**（3–5 条业务结论 + 风险告警，LLM 生成 / 无 Key 规则摘要并标注来源）→ **全局筛选条**（情感分段 / 主题下拉 / **关键词搜索：空格分隔多词为 AND** / **时间范围日期选择** / 筛选标签可单个或全部清除 / 命中计数 / 导出 CSV·Excel）→ **L2 四张 KPI 卡**（大号数值 + 跌涨 / 异常徽章，点击平滑滚动并高亮对应模块）+ 效率对比条 + 可关闭的系统提示条 → 环比与异常预警（空状态弱化）+ 四张 Plotly 交互图（环形图点图例筛选情感、主题与痛点条形点击筛选主题并打开抽屉、趋势双轴图实线 + 虚线面积、统一 Tooltip、选中高亮）+ **周期对比卡片**（当前期 / 基准期日期选择、好评率 / 负面率 / 负面条数前后值与 delta、自动判定改善 / 走弱 / 持平、负面增加 / 减少主题 TOP3）→ **L3 负面痛点业务优先级**（阻断型 > 体验型 > 建议型，同级按优先级分；TOP1 红渐变高亮，附用户原声与建议动作，点击打开主题抽屉）→ **L4 高频观点摘要表**（表头排序 / 列宽拖拽 / 行内展开原文，正向浅绿 / 负面浅红行底色 + hover 整行高亮）→ **L5 原文依据**（默认折叠「展开主题页签与评论明细」，横向主题 Tab、每页 6 条分页、仅看负面、逐条复制原文、搜索词蓝色 + 证据黄色高亮）→ **右侧主题洞察抽屉**（情感分布、核心观点、正负典型原声、建议动作，可一键收起） |
| **数据导入** | 导航右侧全局「导入我的数据」按钮一键进入并回到顶部；**单屏导入工作台（v1.3.1，1440×900 零滚动）**：页头（标题 + 一句说明 + 当前看板状态胶囊）→ 中文拖放上传卡（拖拽 CSV / Excel 或点击选择文件，蓝色胶囊按钮；CSV（UTF-8 / GB18030 自动识别）与 **Excel `.xlsx`（首个工作表）**，解析失败就地中文报错并重置组件）→ 三个次级文字入口「粘贴文本」「下载 CSV 模板」（5 个标准列 + 3 行示例）、「用示例数据体验」→ 上传 / 粘贴成功原地收成**绿色回执**（文件名 / 粘贴文本 · 大小 · 行数 · 列数 + 「更换数据」）→ **识别摘要卡**（字段映射自动匹配徽章 + 只读映射 chips；清洗检查一行结论与状态徽章；「调整字段映射」「查看清洗明细与预览」默认折叠，仅缺必填 / 有过滤去重 / 评分越界时自动展开；缺必填列红字提示并禁用分析）→ 固定标签体系查看与下载 → **操作条**（左侧「待分析数据 / 当前数据」+ 来源与条数，右侧「取消」+ 主按钮「开始分析（N 条）」；默认紧随内容，仅内容超出一屏时吸底并避让云端浮钮）；**待分析 / 已生效双状态**：上传或粘贴后只进入待分析态、旧结果清空但看板未替换，点「开始分析」才生效并回到看板顶部成功提示，点「取消」丢弃并回到示例看板；「粘贴文本」展开 `st.text_area` + 「导入粘贴文本并继续」（每行一条自动生成 `评论ID=P0001…`，最多 5000 行）；开始分析带进度条 + 已处理 X / 共 Y + 失败数 |
| **溯源质检** | 按主题 / 情感 / 低置信度筛选原评；**人工校准**（低置信度 / 全部评论 / 已校准范围选评论 → 修改人工判定情感与主题，留空主题 = 人工判无明确主题 → 保存到 SQLite 并全局重算 / 撤销恢复 / 显示已校准条数与最近更新时间 / 导出校准样本 JSONL 作 Few-Shot 反馈样本）；质量卡（抽检条数、情感一致率、主题完全一致率、低置信度占比、失败跳过率）；混淆矩阵；抽检对比表；`st.data_editor` 现场抽标 20 条实时算一致率；评论级 / 方面级 / 失败记录 CSV 导出 |
| **AI 行动中心** | 口碑周报（4 段结构，可复制 Markdown 源码）；改进任务清单（按 `priority_score` 降序，状态可改并持久化到 SQLite，导出 CSV）；痛点内容生成（客服回复话术 / 产品优化需求描述 / 用户安抚文案，带引用评论 ID）；完整 Markdown 报告导出（含数据附录与周期对比结论） |
| **全局配置** | 左侧栏：情感粒度（三分类 / 二分类）、主题展示数量（TOP5 / 10 / 20，只做展示截断不重跑 LLM）、口径说明（折叠分组）；侧栏可折叠（右上角按钮收起，释放主区宽度）；顶栏：场景预设、数据来源与运行模式徽标、导出报告 |

## 交互与前端工程亮点（v1.1–v1.3.7）

Streamlit 原生交互有限，本项目的看板交互层是专门做的「在 Streamlit 上补前端能力」的工程实践，面试时可重点讲：

- **全局筛选联动**：点击环形图下方图例、主题 / 痛点条形或输入关键词 / 选择时间范围 → 写入筛选状态并重跑 → 命中评论范围、主题排行、负面痛点、摘要表、原文 Tab 与分页全部同步；筛选标签可单个或全部清除；带任一筛选时按范围重算派生指标并按 key 缓存。
- **关键词检索与高亮**：在清洗后原文上做大小写不敏感子串匹配，空格分隔多个词需同时包含（AND）；命中评论参与筛选与主题统计；原文卡片做**单次正则扫描**，同时区分蓝色搜索词 `rl-kw` 与黄色主题证据 `rl-mark`，先逐段 HTML 转义再包裹 `<mark>`，避免注入。
- **周期对比**：默认取最近 7 天为当前期、紧邻前 7 天为基准期，可自选日期；对比好评率 / 负面率 / 负面条数与逐主题负面增减，按「Δ好评率 − Δ负面率」是否超过 ±1pp 自动判定改善 / 走弱 / 持平，并写入 Markdown 报告核心结论。
- **人工校准闭环**：`calibration.py` 在原始 payload 之上叠加校准副本（不改原始结果，评测仍用未校准数据）；校准记录存 SQLite `calibrations` 表，签名变化使看板 / 摘要 / 原文依据 / 行动中心缓存失效并重算；支持撤销与 JSONL 导出。
- **数据可点击下钻**：KPI 卡片点击 → `scrollIntoView` 平滑滚动 + 高亮动画（`rl-flash`）；摘要表行点击 → 内联展开原文片段；主题 Tab 切换后分页浏览评论。
- **图表标准化**：所有图统一字体、hover 模板与主题色；双轴图「条数实线 / 负面率虚线 + 半透明面积」区分量纲；点击选中高亮、其余降低透明度；legend 点击显隐系列。
- **表格增强**：表头点击排序（提及次数 / 负面数）、拖拽列宽、行 hover 高亮、行内展开，均由零依赖原生 JS 完成。
- **零高 iframe 桥接**：Streamlit 自定义组件 iframe 无法触达父页面，`ui.py` 用 1px 高的同源 `st.iframe` 注入一段事件委托脚本到 `window.parent.document`（复制原文、滚动高亮、表格排序 / 展开 / 拖拽、1280px 以下自动收起侧栏），iframe 容器用 CSS 隐藏、不占布局。
- **细节体验打磨（v1.2）**：关键按钮统一 Material 图标；筛选标签统一蓝色胶囊；环形图图例 / 主题条形 / 摘要表 / 原文卡片层级更紧凑；周期对比卡置于四图之后避免首屏拥挤；1366×768 下导出按钮不折行；1280 窄屏五列质量指标字号自适应不再省略号截断；`button:focus-visible` 键盘焦点可见。
- **响应式与密度**：1366×768 无横向滚动；1280px 以下图表 2×2 自动纵向堆叠、KPI 2 列、首次进入自动收起侧栏；≤900px 周期对比指标单列。
- **v1.3 五级视觉分层与决策交互**：
  - **L1 洞察摘要**：`decision.build_rule_insight_brief` 按当前筛选范围用确定性统计拼装 3–5 条结论（口碑现状 / 时段对比 / 最高风险 / 正向亮点 / 优化建议）与异常告警；有 Key 时 `insights.generate_insight_brief` 调用摘要 Prompt，校验条数、tone 枚举与「文案数字必须来自输入统计」，失败回退规则版并标 `warning`；按范围缓存。
  - **L3 业务分级优先级**：`decision.classify_business_tier` 按场景固定映射 + 关键词兜底划分「阻断型 / 体验型 / 建议型」，`prioritize_pains` 输出带分级、原声、建议动作的决策列表；痛点条形图 TOP1 实色、其余透明化，hover 显示业务分级。
  - **右侧主题洞察抽屉**：Streamlit 无原生抽屉，用 `st.container(key="drawer_panel")` + CSS `position: fixed; right:18px; top:84px; width:380px` 实现浮层（≤900px 自动改为底部面板），点击主题条形 / 痛点条形 / 优先级项打开，切换主题或清空筛选自动收起。
  - **L4/L5 视觉降噪**：摘要表正向浅绿 / 负面浅红行底色 + hover 高亮；原文依据整体折叠进 `expander` 默认收起，阅读顺序固定「结论 → 指标 → 图表 → 优先级 → 表 → 明细」，全局筛选条置顶为唯一高频入口。
- **v1.3.3 示例数据状态条**：未导入时看板顶部用 info 蓝状态条把「身份」与「运行模式」拆开——蓝色「示例数据」徽章 + 加粗「当前看的不是你的评论」+「内置 99 条合成示例」+ 次级说明，右侧就近「导入我的数据」按钮直达工作台；配置 LLM Key 后仍保留身份徽章（旧版遇 LLM 模式直接 return，示例身份消失），大模型全部失败切规则仍用红色强提示；三场景示例统一 99 条，追加评论用独立 seed 只加在末尾，原有行与 ID 逐字不变，60 条人工评测集继续对齐。
- **v1.3.1 单屏导入工作台与吸底操作条**：Streamlit 原生上传组件不支持改文案，用 `::before / ::after` 把 dropzone 改写成中文拖放卡、隐藏原生说明并把按钮改为「选择文件」；上传 / 粘贴成功后用 `.rl-import-flag.is-uploaded` 让拖放卡原地隐藏、换成绿色回执；「开始分析」所在操作条默认在文档流内紧随内容（v1.3.2 起，避免一屏内离内容太远）；仅当主区内容超出一屏（展开明细 / 矮窗口）时才由 `__rlPlaceDock()` 加 `.is-fixed` 吸底（`sticky` 在 Streamlit 竖向 flex 容器内不生效）：先还原动态 `padding-bottom` 估算回到文档流后的总高度再判断（避免收起明细后 padding 把页面撑高导致永远吸底），吸底时按主区 `getBoundingClientRect()` 对齐 left / width 并查找顶层文档中右下角的「Manage app」浮钮自动抬升避让；桥接 iframe 每次重跑会重建，故观察器 / resize / 600ms 定时器每次注入都重新注册；切页回顶由 `__rlAfterRender('scrollTop')`（40 / 200 / 480ms 多次置顶）+ `MutationObserver` 兜底；上传 / 粘贴只进入「待分析」态，点「开始分析」才替换看板并给出成功提示。
- **v1.3.8 数字核验等价写法修复**：线上 qwen-plus 已验证会写「负面提及率 50%」「负面率 70%」，而统计 JSON 里是 `50.0` / `70.0`，原字符串比对把同一个数判成「出现输入外的数字」导致洞察摘要总是回退规则版。`find_unverified_numbers` 改为数值比较（50 与 50.0 等价，50.5、44 这类真不一致仍拦截）；后台任务 key 加构建标记前缀防跨版本陈旧结果。\n- **v1.3.7 洞察摘要异步生成（首屏零等待）**：命中缓存后管线只需 0.01 秒，但看板顶部「智能舆情洞察摘要」会在首屏同步调用大模型，约 20 秒才出页面（每次切换筛选也会重算）。改为 `insights.AsyncBriefRunner` 后台线程生成：首屏立即展示规则引擎版并标注「大模型解读生成中」，由 `st.fragment(run_every=1.2)` 轮询完成后整页刷新自动替换为大模型版；后台任务并发上限 4、异常自动回退规则版，轮询在有结果后停止。\n- **v1.3.6 大模型调用提速**：云端口径实测 95 条要 178 秒（每批 20 条串行）。改为**批次并发**（`LLM_CONCURRENCY` 默认 4，`ThreadPoolExecutor`，结果按原批次顺序合并、进度按完成批次刷新）、**默认每批 10 条**（`BATCH_SIZE` 默认 20→10，输出更短更快出进度）、**单次超时 60→120 秒**（`LLM_TIMEOUT`，避免慢响应被超时重试放大耗时）；对百炼通义千问显式传 `enable_thinking=False` 关闭思考模式（端点不支持时自动去掉参数回退），`Usage` 计数加锁防并发丢失；三个参数均可通过环境变量或 Streamlit Secrets 调整。
- **v1.3.5 云端热更新缓存自愈修复**：`app.py` 的 `_LOCAL_MODULES` 补齐 `decision`（此前遗漏，v1.3.4 新增 `takeaway_*` 后 Cloud 热进程命中旧 `decision` 缓存报 ImportError），并新增回归测试锁定「清单必须覆盖根目录全部本地模块、且 `_BUILD_TAG` 与 `config.BUILD_TAG` 一致」；`BUILD_TAG` 升至 `1.3.5` 触发线上进程弹出全部 15 个本地模块重导入。
- **v1.3.4 案例复盘与图表叙事**：新增 `docs/CASE_STUDY.md`（钩子 → 执行摘要 → 图配数据事实/业务含义 → 口径与验收 → 局限 → AI 参与 → 可复现）；看板四张图各加一行确定性「结论」句（无 LLM 也出，来自 `decision.takeaway_*`）、关键比例补分母（如「负面提及率 50.0%（9/18）」）、情感趋势图在右侧负面率轴画整体基线虚线（27.3%）、优先级列表标注「高于/低于基线」、完整 Markdown 报告首屏新增「执行摘要」三段（样本口径 → 结构发现 → 首要行动）。`BUILD_TAG` 升至 `1.3.4`。
- **安全**：所有模型与用户文本经 `ui.esc()` 转义；关键词与证据高亮统一走 `ui.highlight_text()` 单次扫描，先转义再包裹 `<mark>`。

## 架构与数据流

```mermaid
flowchart LR
    A[CSV / Excel / 粘贴文本 / 示例数据] --> B[cleaning.py<br/>映射·清洗·脱敏·去重]
    B --> C[pipeline.py<br/>分批抽取·缓存·重试·跳过]
    C <--> D[llm_client.py<br/>OpenAI 兼容 JSON 模式]
    C -. 无 Key/失败 .-> E[fallback.py<br/>规则降级引擎]
    C --> F[(storage.py<br/>SQLite 缓存 / runs / 任务状态 / calibrations)]
    C --> G[payload.json<br/>reviews + aspects + meta]
    G --> CAL[calibration.py<br/>人工校准叠加·JSONL 样本]
    CAL --> H[analytics.py<br/>KPI·主题·趋势·环比·异常·关键词/时间筛选·周期对比]
    G --> I[evaluation.py<br/>一致率·混淆矩阵·现场抽标]
    G --> J[insights.py<br/>摘要·周报·任务·话术·洞察摘要]
    H --> DEC[decision.py<br/>业务分级·痛点优先级·规则洞察·抽屉详情]
    G --> DEC
    DEC --> K[app.py<br/>4 个功能区]
    J --> K
    I --> K
    CAL --> K
    H --> L[export.py<br/>CSV / Excel / Markdown 报告]
    K <--> U[ui.py<br/>样式 · HTML 卡片 · 关键词高亮 · 表格 / 复制 / 滚动交互]
```

**模块职责**

| 文件 | 职责 |
|---|---|
| `app.py` | Streamlit 页面状态与布局组合，不写业务计算（L1–L5 页面编排、筛选与周期对比、关键词、校准状态、洞察摘要缓存、主题抽屉状态、四页渲染） |
| `ui.py` | 展示层：全局 CSS 设计令牌、HTML 片段（KPI 卡 / 筛选 / 洞察摘要 / 业务优先级列表 / 主题抽屉 / 摘要表 / 评论卡 / 周期对比 / 空状态）、父页面交互脚本注入、HTML 转义与关键词 / 证据高亮 |
| `decision.py` | 业务决策层（v1.3）：业务分级映射与痛点优先级排序、规则版洞察摘要、主题抽屉详情（纯函数，不依赖 Streamlit） |
| `config.py` | 读取 `.env` / `st.secrets`、路径、场景与标签读取 |
| `cleaning.py` | CSV / Excel（openpyxl）解析、粘贴文本转表、字段映射猜测、文本清洗、PII 打码、去重、清洗报告 |
| `schema.py` | Pydantic v2 结果契约与规范化（枚举校验、evidence 子串校验、截断） |
| `prompts.py` | 全部 Prompt 模板（抽取 / 摘要 / 周报 / 行动文案 / 洞察摘要）+ `PROMPT_VERSION` |
| `llm_client.py` | OpenAI 兼容客户端：JSON 模式、超时重试、宽松 JSON 解析、用量统计 |
| `fallback.py` | 规则降级引擎：情感词典 + 否定识别 + 每场景标签关键词 |
| `pipeline.py` | 批量抽取管线：缓存 → 分批 → 校验 → 单条重试 1 次 → 失败跳过 → 落库 |
| `storage.py` | SQLite（`runs / reviews / aspects / cache / task_status / calibrations`），不可写时自动降级为内存 |
| `calibration.py` | 人工校准叠加（情感 / 主题）、校准样本 JSONL 导出、变更摘要；空校准时直接复用原 payload |
| `analytics.py` | 指标聚合：KPI、主题/痛点、趋势、环比、异常检测、优先级分、提效倍数；统一筛选入口 `filter_payload`（情感 / 主题 / 日期 / 关键词 AND）与周期对比 `compare_periods` |
| `evaluation.py` | 人工评测集评测、混淆矩阵、现场抽标计算 |
| `insights.py` | 主题摘要、周报、任务清单、痛点文案、**洞察摘要**（LLM + 规则模板兜底 + 数字核验） |
| `export.py` | CSV（UTF-8-SIG）、Excel（openpyxl 两 sheet：筛选结果 / 筛选说明）与完整 Markdown 报告（含周期对比结论） |
| `scripts/` | `gen_demo_data.py` 生成示例数据；`precompute_demo.py` 生成预计算结果；`eval_report.py` 生成评测报告；`capture_assets.py` 自动生成 24 张截图、预览 GIF 与演示视频（仅素材生成用，运行项目不需要 playwright） |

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
| 关键词搜索 | 在清洗后原文上做大小写不敏感子串匹配；空格分隔多个词为 AND（同时包含） | 空关键词不筛选；命中评论参与主题排行 / 痛点 / 摘要 / 原文统计 |
| 时间范围筛选 | 评论日期闭区间 `[start, end]`；默认全量 | 启用时间筛选时无日期评论不计入；看板筛选条与筛选结果导出 / 筛选标签同步 |
| 周期对比 | 当前期 vs 基准期（默认最近 7 天 vs 紧邻前 7 天；跨度不足按中点切分）；`signal = Δ好评率pp − Δ负面率pp`，`abs(signal) < 1.0` 判「基本持平」，否则正为「改善」、负为「走弱」 | 单日数据不计算；主题按当前期与基准期的负面提及去重评论 ID 集合差统计 |
| 业务分级与优先级排序（v1.3） | 先按场景固定映射 `TIER_BY_SCENARIO`（阻断型 / 体验型 / 建议型，如影视「故事逻辑」→ 阻断型、电商「功能性能 / 包装破损 / 退换货」→ 阻断型、APP「稳定性闪退 / 登录注册 / 会员付费 / 扣费退款」→ 阻断型），未命中走主题关键词兜底、默认建议型；排序 key `(-tier_rank, -priority_score, -negative, -neg_rate, topic)` | 只影响决策列表与图表高亮顺序，不改变原始指标；`prioritize_pains` 上限 8、看板展示前 6 |
| 洞察摘要（v1.3） | 规则版由确定性统计拼装 3–5 条（口碑现状 / 时段对比 / 最高风险 / 正向亮点 / 优化建议）；LLM 版只喂统计 JSON 与代表原声，输出 3–5 条 `tone ∈ {info,risk,good,action}` 并与告警条 | 条数 / tone / 数字核验失败回退规则版并附 `warning`；按筛选范围缓存 |

### 5. 人工校准与反馈闭环

- **不改原始 AI 结果**：`calibration.py::apply_calibrations` 返回叠加副本，`calibrations` 表按 `(run_id, review_id)` 存人工判定；评测（`evaluation.py`）始终读未校准 payload，原始抽取记录不被覆盖。
- **可修正范围**：整体情感（正向 / 中性 / 负向）、主题（从当前场景固定标签中多选；清空 = 人工判定「无明确主题」，会移除该评论的 aspects；只改情感不改主题时保留原 aspects 并标 `manual`）。
- **全局重算**：保存 / 撤销后 `_calib_sig` 变化，看板 KPI、主题排行、摘要表、原文依据、AI 行动中心与导出报告全部按校正后的有效 payload 重算；校准情感后的评论置信度记为 1.0 并显示「已人工校准」徽章。
- **反馈样本**：可导出 JSONL（每行含 `review_id / content / date / ai{sentiment,topics} / human{sentiment,topics} / updated_at`），用于 Few-Shot 示例或 Prompt 回归测试。

### 6. 永不黑屏的降级设计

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

### 自动化测试（108 个用例，全部离线，不访问网络）

```bash
python -m pytest -q
# 108 passed
```

覆盖：清洗与脱敏、CSV / Excel 解析与粘贴文本转表、字段猜测；Pydantic 校验（未知标签丢弃、证据降级、截断、中文别名）；JSON 宽松解析；规则引擎（证据子串、否定识别、无评分词典兜底）；管线（缓存命中、单条重试、批次失败降级、全部失败不崩）；存储降级与校准表 CRUD；指标口径（好评率两种模式、去重计数、优先级公式、异常检测、环比门槛、提效倍数、关键词多词 AND、时间范围规范化与组合筛选、周期对比判定与主题增减）；业务决策层 `decision.py` 7 个用例（分级映射与关键词兜底、阻断型优先排序、规则洞察摘要结构、LLM 洞察校验与数字核验 / 回退、主题抽屉详情、AppTest 页面顺序 / 优先级列表 / 抽屉开合 / 筛选范围联动）；评测与现场抽标；文案与报告生成（防幻觉数字核验与回退、周期对比写入报告）；导出（BOM、列、Excel 两 sheet、报告章节）；展示层 `ui.py` 10 个单测（HTML 转义、关键词 / 证据单次扫描高亮、摘要表排序 / 拖拽 / 展开标记、KPI 跳转属性、评论卡复制与校准徽章、周期对比卡片 HTML 与空状态、洞察摘要 / 优先级列表 / 抽屉 HTML）；以及 18 个 AppTest 页面主链路（默认看板、四图、全局筛选联动与清除、关键词搜索与高亮 / 多词无命中空状态、时间范围筛选与周期对比、人工校准保存 / 全局重算 / JSONL 导出 / 撤销、Excel 与粘贴文本导入分析、提示条关闭与复现、导航四页、开始分析自动跳转、参数切换、周报生成、v1.3 层级顺序与主题抽屉、v1.3.1 数据导入工作台页头与识别摘要 / 粘贴进入待分析态与取消 / 缺必填列禁用开始分析）。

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
  7. 卡片内 `#####` 标题的容器高度被 flex 压缩为 3px，导致标题与下方说明重叠 → 为标题容器设置 `min-height` 并固定 h1 容器高度；顶栏默认白色遮住页面标题 → 顶栏改为透明背景 + 透传点击；
  8. 校准主题存储测试发现 `storage.set_calibration` 未对 topic 去空白（存成 `' 台词 '`）→ 统一 `strip()` 并过滤空项；保存后看板缓存不刷新 → 将校准签名并入 `_analysis_key` / scoped 缓存键与导出缓存键；
  9. 1366 宽度下筛选条「导出 Excel」因列宽不足折行被卡片裁切 → 调整筛选条列宽比例并给导出按钮 34px 紧凑高度；1280 宽度下质量校验五列指标「0 条 / 0.0%」被省略号截断 → 窄屏媒体查询自适应字号；
  10. 周期对比卡片原放在筛选条与环比之间，导致首屏过长 → 移到 2×2 图表之后，既保持「总览 → 图表 → 对比 → 明细」的阅读顺序，也让 1366×768 首屏更紧凑；
  11. Streamlit Cloud 热进程在代码更新后仍缓存旧本地模块，`from analytics import ALL_TOPICS` 报 `ImportError` → 启动时比对 `config.BUILD_TAG`，不一致则 `sys.modules.pop` 全部 15 个本地模块（含 `decision`）并 `importlib.invalidate_caches()` 重导入；
  12. 业务优先级的负面率字段曾残留写坏的统计表达式 → 改为统一从 `analysis["sentiment"]["pcts"]` 取值并补 `test_decision.py` 断言；
  13. Streamlit 1.68 的 `selectbox` 是 react-aria ComboBox（`.react-aria-ComboBox` + `[role="option"]`），且 `full_page=True` 截不到内部滚动容器 → 浏览器验收改用逐块 `scroll_into_view_if_needed()` 截图，主题下拉打开抽屉实测通过。
- **如何验证 AI 产出**：104 个 pytest（含 18 个 AppTest 页面交互测试 + 11 个 `ui.py` 展示层单测 + 8 个 `decision.py` 决策层用例）；`scripts/precompute_demo.py` 每次生成后自动断言「标签必须在枚举内」「证据必须是原文子串」；`scripts/eval_report.py` 可复现评测数字；`scripts/capture_assets.py` 用真实浏览器演示全部交互并输出 24 张截图 / 预览 GIF / 演示视频。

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
| `BATCH_SIZE` | 每批评论数（1–50），越小单批越快出进度；可用 Secrets 覆盖 | 10 |
| `LLM_TIMEOUT` | 单次调用超时秒数；可用 Secrets 覆盖 | 120 |
| `LLM_CONCURRENCY` | 同时在途的批次数（1–8）；可用 Secrets 覆盖 | 4 |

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

- 演示视频（v1.2 录制，主链路交互一致）：[docs/video/reviewlens-demo.mp4](docs/video/reviewlens-demo.mp4)（80.8 秒，1280×720，H.264，6.1 MB，底部中文字幕条，`timings.json` 记录时长；脚本真实操作：关键词搜索 → 原文蓝色高亮 → 清除关键词 → 图例筛选联动 → KPI 跳转高亮 → 周期对比 → 摘要表行内展开 → 原文 Tab 分页 → 粘贴文本入口 → 开始分析 → 混淆矩阵与抽检样例 → 人工校准保存 / 撤销 → 周报与话术 → 报告导出）；预览 GIF：[docs/video/reviewlens-preview.gif](docs/video/reviewlens-preview.gif)（首屏 6 秒，1.2 MB）。**v1.3 新增的洞察摘要（L1）/ 业务优先级列表（L3）/ 主题抽屉**见下方静态截图 22–24，**v1.3.1 导入工作台**见截图 05 / 06 / 21。
- 静帧截图：`docs/images/01-dashboard.png` ~ `24-topic-drawer.png`（24 张，1440×900，其中 `03-dashboard-full.png` 为全页长图，`17`–`21` 为 v1.2 关键词搜索 / 原文高亮 / 周期对比 / 人工校准 / 粘贴导入，`22`–`24` 为 v1.3 洞察摘要与优先级 / 优先级列表 / 主题抽屉；`05`–`07` 与 `21` 已按 v1.3.1 / v1.3.2 导入工作台重拍）。
- 一键重录（需要本机有 Edge；先启动服务，再执行）：

```bash
python -m streamlit run app.py --server.headless true --server.port 8512
pip install playwright imageio-ffmpeg -i https://mirrors.cloud.tencent.com/pypi/simple
python scripts/capture_assets.py --url http://localhost:8512 --mode all   # shots / video / all
```

脚本会真实点击导航、输入关键词并检查命中条数与高亮数量、展开混淆矩阵与现场抽标、保存再撤销人工校准、进入数据导入工作台展开清洗明细、点「粘贴文本」导入并断言进入「待分析」回执态、点击「开始分析」、生成周报与客服话术；视频录制结束后会通过页面「撤销校准」恢复原始示例状态，数据库无残留。

### 部署与演示（状态清单）

- [x] 60–90 秒演示视频（带中文字幕）：`docs/video/reviewlens-demo.mp4`（80.8 秒，6.1 MB）
- [x] 首屏截图、全页长图、24 张界面截图与预览 GIF 入 `docs/images/`、`docs/video/`
- [x] README 内嵌截图与视频入口；Release Notes：`docs/release_notes_v1.0.0.md`、`v1.1.0.md`、`v1.2.0.md`、`v1.3.0.md`、`v1.3.1.md`、`v1.3.2.md`、`v1.3.3.md`、`v1.3.4.md`、`v1.3.5.md`、`v1.3.6.md`、`v1.3.7.md`、`v1.3.8.md`
- [x] 推送 GitHub，并在仓库 About 填写简介与 Topics：`streamlit`, `llm`, `prompt-engineering`, `sentiment-analysis`, `aspect-based-sentiment`, `data-analysis`, `ai-application`, `python` 等
- [x] Streamlit Cloud 部署并回填在线体验链接到本 README 顶部：https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/
- [x] GitHub Actions CI 通过（`.github/workflows/ci.yml`：安装依赖 → `compileall` 语法校验 → 明文密钥扫描 → `pytest`；部署依赖 Streamlit Cloud 绑定 `main` 自动重新部署，Actions 中不保存部署密钥）
- [x] Release v1.0.0 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.0.0
- [x] Release v1.1.0 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.1.0
- [x] Release v1.2.0 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.2.0（tag `v1.2.0`）
- [x] Release v1.3.0 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.0（tag `v1.3.0`）
- [x] Release v1.3.1 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.1（tag `v1.3.1`，导入工作台重构）
- [x] Release v1.3.2 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.2（tag `v1.3.2`，操作条按需吸底 + 避让云端浮钮）
- [x] Release v1.3.3 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.3（tag `v1.3.3`，示例数据状态条 + 三场景示例 99 条）
- [x] Release v1.3.4 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.4（tag `v1.3.4`，图表结论句 + 比例分母 + 趋势基线 + 报告执行摘要 + 案例复盘页）
- [x] Release v1.3.5 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.5（tag `v1.3.5`，云端热进程缓存自愈补齐 `decision`）
- [x] Release v1.3.6 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.6（tag `v1.3.6`，批次并发 + 每批 10 条 + 超时 120s + 关闭 Qwen 思考模式）\n- [x] Release v1.3.7 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.7（tag `v1.3.7`，洞察摘要后台生成 + 首屏立即展示规则版并自动替换）\n- [x] Release v1.3.8 已发布：https://github.com/Crystal-hub09/reviewlens/releases/tag/v1.3.8（tag `v1.3.8`，数字核验按数值等价比较，修复 50% 与 50.0 误判）

## 目录结构

```
reviewlens/
├─ app.py                    # Streamlit 入口（4 个功能区）
├─ ui.py                     # 展示层：全局样式、HTML 卡片、关键词/证据高亮、父页面交互脚本
├─ config.py                 # 环境变量 / secrets / 场景与标签读取
├─ cleaning.py               # CSV / Excel 解析、粘贴文本转表、字段映射、清洗、脱敏、去重、清洗报告
├─ schema.py                 # Pydantic 结果契约与规范化校验
├─ prompts.py                # 全部 Prompt 模板与版本
├─ llm_client.py             # OpenAI 兼容客户端（JSON 模式 / 重试 / 用量）
├─ fallback.py               # 规则降级引擎
├─ pipeline.py               # 批量抽取管线（缓存 / 重试 / 跳过 / 进度回调）
├─ storage.py                # SQLite（含 calibrations 表）+ 内存降级
├─ calibration.py            # 人工校准叠加、校准样本 JSONL、变更摘要
├─ analytics.py              # 指标聚合（KPI / 主题 / 趋势 / 环比 / 异常 / 优先级分 / 筛选 / 周期对比）
├─ evaluation.py             # 一致率 / 混淆矩阵 / 现场抽标
├─ insights.py               # 摘要 / 周报 / 任务 / 话术 / 洞察摘要（LLM + 模板兜底 + 数字核验）
├─ decision.py               # 业务决策层（v1.3）：业务分级与痛点优先级排序、规则洞察摘要、主题抽屉详情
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
│  └─ capture_assets.py      # 用 Playwright + 本机 Edge 自动生成 24 张截图、预览 GIF 与演示视频
├─ docs/
│  ├─ PRD.md                 # 产品需求、口径、Prompt 设计、排期（唯一口径来源，v2.5）
│  ├─ eval_report.md         # 可复现评测报告
│  ├─ test_reviews_movie.csv # 95 条影视短评测试 CSV（覆盖关键词 / 时间范围 / 周期对比 / 校准）
│  ├─ release_notes_v1.0.0.md ~ release_notes_v1.3.8.md # Release Notes
│  ├─ images/                # 24 张界面截图（1440×900，含全页长图；17–21 为 v1.2，22–24 为 v1.3；05–07 / 21 已按 v1.3.1 / v1.3.2 重拍）
│  └─ video/                 # reviewlens-demo.mp4（80.8s，H.264）、reviewlens-preview.gif、timings.json
├─ tests/                    # 108 个 pytest 用例（离线，含 18 个 AppTest + 11 个 ui.py 单测 + 11 个 decision 用例）
├─ .github/workflows/ci.yml  # GitHub Actions：安装依赖 → compileall + 密钥扫描 → pytest
├─ .streamlit/config.toml    # 基础主题配置
├─ .devcontainer/            # 开发容器配置（GitHub Codespaces / VS Code Dev Containers）
├─ requirements.txt / .env.example / .gitignore / LICENSE / README.md
```

## 开发进度

- [x] **Day 1** 仓库脚手架与 PRD v2.0；3 场景固定标签体系（43 个标签）；3 套合成示例数据；数据导入、字段映射、清洗报告
- [x] **Day 2** 抽取管线（Pydantic 校验 / 单条重试 / 失败跳过 / SQLite 缓存与内存降级）、规则降级引擎、3 套预计算示例结果
- [x] **Day 3** 核心看板（KPI / 环比 / 异常预警 / 四图 / 观点摘要 / 原文下钻 / 参数切换）
- [x] **Day 4** 溯源质检（60 条评测集 / 混淆矩阵 / 现场抽标 / CSV 导出）与 AI 行动中心（周报 / 任务 / 话术 / 报告导出）
- [x] **Day 5** pytest 首版 62 个（后续迭代增至 108 个）+ 评测报告脚本 + README 定稿 + CI 配置
- [x] **素材** 自动截图 16 张 + 带字幕演示视频 + 预览 GIF + Release Notes；本地 tag `v1.0.0`
- [x] 发布：推送 GitHub（CI 通过）、About/Topics、Release v1.0.0、Streamlit Cloud 在线体验上线
- [x] **v1.1 交互升级** 侧栏可折叠与分组、Tab 化导航与切换过渡、可关闭提示条、全局筛选联动（环形图图例 / 条形点击 / 筛选标签）、KPI 卡片跳转高亮、统一 Tooltip 与双轴图虚实区分、摘要表排序 / 列宽拖拽 / 行内展开、原文主题 Tab 与分页复制、筛选结果 CSV / Excel 导出、空状态与 1280px 响应式；新增 `ui.py` 与 9 个测试（共 71 个）
- [x] **v1.2 分析闭环升级** 全文关键词检索（多词 AND + 蓝色高亮）、时间范围筛选与周期对比（结论写入报告）、人工校准闭环（SQLite 持久化 / 撤销 / JSONL 反馈样本）、Excel 上传与粘贴文本导入、UI 体验打磨（图标 / 筛选胶囊 / 周期对比卡 / 响应式指标字号）；新增 `calibration.py` 与 17 个测试（共 88 个）
- [x] **v1.3 决策看板改造** L1 智能洞察摘要（规则 / LLM + 数字核验）、L2 KPI 徽章、L3 负面痛点业务分级优先级（阻断型 > 体验型 > 建议型 + 原声 + 建议动作 + TOP1 高亮）、L4 摘要表行底色与 hover、L5 原文依据默认折叠、右侧主题洞察抽屉、筛选条置顶与阅读顺序重排；新增 `decision.py` 与 7 个测试（共 95 个）；CI 增加语法校验与密钥扫描
- [x] **v1.3.1 导入体验重构** 页签更名「数据导入」；单屏导入工作台（中文拖放卡 / 原地绿色回执 / 字段映射与清洗检查折叠摘要 / 吸底「开始分析」/ 缺必填禁用）；「待分析 / 已生效」双状态与取消；切页回顶；看板 L1 洞察摘要移至筛选条之前；新增 2 个 AppTest（共 97 个）；重拍截图与文档同步；`BUILD_TAG` 升至 `1.3.1`
- [x] **v1.3.2 操作条按需吸底** 默认紧随内容（1440×900 空态 792–850，零滚动）；仅内容超出一屏（展开明细 / 矮窗口）时吸底并动态补 `padding-bottom`；吸底时识别并避让 Streamlit Cloud 右下角「Manage app」浮钮（bottom 10 → 58px）；修复重跑后桥接脚本定时器失效；重拍截图、PRD v2.4 / README / Release Notes 同步；`BUILD_TAG` 升至 `1.3.2`
- [x] **v1.3.3 示例标注与数据扩充** 看板示例数据状态条（身份徽章 + 导入动作 + 降级次级说明，LLM 模式保留身份）；三场景示例统一 99 条（保留原行与 ID，追加池独立 seed，评测集 60 条仍对齐、指标不变）；PRD v2.5 / README / Release Notes 同步；`BUILD_TAG` 升至 `1.3.3`

## 路线图（暂不做 / Backlog）

共现 lift 关系图、AI 起草标签体系、对话式问数（只读 SQL）、PDF / Word 报告、多平台采集、图像 / 视频水印溯源、多用户与权限、定时任务与推送；以及根据评论分析产品完整链路评估后**暂不纳入本期**的项：无监督语义聚类（需嵌入模型与聚类依赖，偏离轻量演示定位）、按周 / 月自定义聚合粒度（当前以日期范围 + 周期对比覆盖核心场景）、自定义负面预警阈值、工单负责人 / 处理进度字段、多项目 / 多数据源管理。

## 数据与合规

- 示例数据为**合成数据**，仅用于演示；`golden_labels.csv` 为基于示例数据的人工标注，供评测复现。
- 不做爬虫、不采集真实用户数据；上传数据仅在本机会话与 `data/app.db`（已 gitignore）中处理，手机号 / 邮箱在清洗阶段打码。
- 参考的开源项目仅借鉴思路，未复制其代码；本项目采用 MIT 许可。

## License

[MIT](LICENSE)
