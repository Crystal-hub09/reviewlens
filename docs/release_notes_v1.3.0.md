# ReviewLens v1.3.0 · 决策看板升级：L1–L5 视觉分层 / 洞察摘要 / 业务优先级 / 主题抽屉

> 从「分析工具」升级为「面向业务落地的舆情决策看板」：用固定阅读顺序与五级视觉分层替代平铺布局，新增智能洞察摘要、负面痛点业务分级优先级、右侧主题洞察抽屉，并补全 CI 语法校验与密钥扫描。

发布日期：2026-12-16 ｜ 许可：MIT ｜ 在线体验：[reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app](https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/)

![洞察摘要与核心指标](https://raw.githubusercontent.com/Crystal-hub09/reviewlens/main/docs/images/22-insight-priority.png)

## 这个版本新增什么

### L1 智能舆情洞察摘要（看板首个卡片）

- 顶部独立卡片输出 **3–5 条业务结论 + 风险告警**：口碑现状、时段对比、最高风险问题、正向亮点、业务建议；每条带标签胶囊与语义色（信息蓝 / 风险红 / 亮点绿 / 行动蓝），告警条浅红底 + 红点。
- 无 LLM Key 时由 `decision.build_rule_insight_brief` 用确定性统计拼装（规则降级，卡片右上标注「规则引擎」）；配置 Key 后走 `insights.generate_insight_brief`（新增 `build_insight_messages` Prompt），结构校验 3–5 条、tone 枚举，并做**数字核验**（文案数字必须来自输入统计），失败自动回退规则版并附 `warning`。
- 洞察摘要跟随全局筛选范围（情感 / 主题 / 时间 / 关键词），按范围缓存；没有数据时输出 1 条提示而不是空白。

### L3 负面痛点业务优先级（分级 > 提及量）

- 新增 `decision.py`：按「**阻断型 > 体验型 > 建议型**」分级排序，同一分级内再按 `priority_score`、负面条数、负面率排序。
- 场景固定映射 + 关键词兜底：影视「故事逻辑」→ 阻断型；电商「功能性能 / 包装破损 / 退换货」→ 阻断型；APP「稳定性闪退 / 登录注册 / 会员付费 / 扣费退款」→ 阻断型；未收录主题按关键词兜底（如「闪退 / 支付 / 无法使用」→ 阻断型）。
- 决策列表每项展示：序号、分级胶囊、主题、负面条数 / 负面提及率 / 优先级分、**用户原声**、**建议动作**；TOP1 红渐变高亮。
- 负面痛点条形图同步调整：TOP1 实色高亮、其余降低透明度，hover 增加业务分级。

### 右侧主题洞察抽屉

- 点击主题排行条形 / 痛点条形 / 业务优先级列表项 → 右侧固定抽屉展示：主题与分级、情感分布条（正 / 中 / 负）、核心观点、负面典型原声、正向典型原声、建议动作。
- Streamlit 无原生抽屉，采用 `st.container(key="drawer_panel")` + 固定定位浮层实现（`right:18px; top:84px; width:380px`），≤900px 自动切换为底部面板；「收起详情」按钮、切换主题、清空 / 重置筛选都会同步收起。
- 数据由 `decision.topic_drawer_detail` 生成，`ui.topic_drawer_html` 渲染。

### 五级视觉分层与阅读顺序重排

- 固定阅读顺序：**L1 洞察摘要 → 全局筛选条 → L2 KPI 卡 → 4 张交互图 + 周期对比 → L3 痛点业务优先级 → L4 摘要表 → L5 原文依据**；全局筛选条从 KPI 之后移到 KPI 之前，成为唯一高频操作入口。
- **L2**：KPI 卡大号主色数值 + 小号灰色标签 + 涨跌 / 异常徽章（绿好红坏），点击平滑滚动定位并高亮。
- **L4**：摘要表表头底色加深加粗（`#EEF2F7`）；正向行浅绿 / 负面行浅红 / 中性浅灰底色，hover 整行高亮 `#EEF4FF`。
- **L5**：原文依据（主题页签 + 评论明细）整体折叠进 `st.expander("展开主题页签与评论明细")`，默认收起，只留溯源时展开；打开主题抽屉时自动展开。
- 左侧栏仅保留低频配置（情感粒度 / 主题数量 / 口径说明），系统提示条可关闭，空状态与「样本不足」保持浅灰弱化。

### 工程与 CI

- 新增纯函数模块 `decision.py`（不依赖 Streamlit）：`classify_business_tier`、`prioritize_pains`、`build_rule_insight_brief`、`topic_drawer_detail`。
- `prompts.py` 新增 `build_insight_messages`；`insights.py` 新增 `generate_insight_brief`（LLM + 数字核验 + 规则回退）；`ui.py` 新增 `insight_brief_html`、`priority_list_html`、`topic_drawer_html` 及对应样式；`app.py` 新增洞察摘要缓存 `_get_insight_brief`、抽屉状态 `drawer_topic` 与页面重排。
- 修复 Streamlit Cloud 热进程缓存旧本地模块导致 `ImportError` 的问题：启动时对比 `config.BUILD_TAG`，不一致则弹出全部 14 个本地模块并 `importlib.invalidate_caches()` 后重新导入。
- `.github/workflows/ci.yml` 升级为：依赖安装 → `python -m compileall` 语法校验（全部模块与 tests）→ 明文密钥扫描（`sk-` 模式）→ `pytest -q`；部署依赖 Streamlit Cloud 绑定 `main` 自动重新部署，Actions 中不保存部署密钥。
- 新增 `tests/test_decision.py`（7 个用例）与 `docs/test_reviews_movie.csv`（95 条影视测试评论，覆盖关键词 / 时间范围 / 周期对比 / 人工校准）；共 **95 个 pytest 全部通过**（含 16 个 AppTest + 10 个 `ui.py` 单测）。
- `scripts/capture_assets.py` 适配 v1.3：自动展开 L5 面板、打开 / 收起主题抽屉，输出 24 张截图。

## 素材更新

- 重拍全部界面截图（24 张，1440×900）：新增 `22-insight-priority.png`（L1 洞察摘要 + L2 KPI）、`23-priority-list.png`（L3 业务优先级列表）、`24-topic-drawer.png`（右侧主题抽屉）。
- 文档同步：`docs/PRD.md` v2.2（新增 §6.0 五级视觉分层与决策交互、业务分级与洞察摘要口径、CI 规范）；README 更新测试数、模块表、交互亮点与开发进度。
- 演示视频为 v1.2 录制（主链路交互一致）；v1.3 新增界面见上述 3 张截图。

## 已知局限（如实声明）

- 洞察摘要与主题抽屉在未配置 `LLM_API_KEY` 时为规则引擎输出，页面已标注「规则引擎」；其质量上限低于大模型版本。
- 业务分级映射是**人工配置的固定表**（可按业务调整 `TIER_BY_SCENARIO`），不是模型自动判断；默认演示数据的影视场景只有「故事逻辑」归入阻断型。
- 摘要表 / 图表仍以计数与占比为主，不做统计显著性检验。
- 本版未包含：相似评论语义聚类（需嵌入模型，偏离轻量演示定位）、图表导出为图片、PDF / Word 报告、多用户权限。
