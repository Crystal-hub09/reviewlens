# ReviewLens v1.3.2 · 导入操作条按需吸底：紧贴内容、避让云端浮钮

> 修复 v1.3.1 上线后用户实拍反馈的两个问题：一屏放得下时「开始分析」被固定吸底、离内容太远；Streamlit Cloud 右下角的「Manage app」浮钮正好盖住主按钮。

发布日期：2026-12-16 ｜ 许可：MIT ｜ 在线体验：[reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app](https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/)

![数据导入工作台（操作条紧贴内容）](https://raw.githubusercontent.com/Crystal-hub09/reviewlens/main/docs/images/05-data-import.png)

## 为什么改

v1.3.1 把「开始分析」放在 `position: fixed; bottom: 10px` 的吸底条里，在任何情况下都贴在视口最底：

- 内容压缩到一屏内之后，页面中部以下是大片留白，主按钮孤零零挂在屏幕最底，与「上传 → 核对 → 开始分析」的内容动线脱节（用户反馈「太远了」）；
- Streamlit Cloud 右下角有常驻的「Manage app」浮钮，正好叠在吸底条右侧的主按钮上（用户反馈「正好被挡住了」）。

## 这个版本改了什么

### 1. 操作条默认回到文档流，紧跟内容

- `.st-key-import_dock` 默认 `position: static`：排在「标签体系」折叠条下方、内容末尾，离识别摘要与标签体系只有一行间距（1440×900 空态：内容底 783 → 操作条 792–850），整页仍零滚动。
- 视觉保持独立卡片（浅蓝描边 + 左侧主题色竖条 + 轻阴影），一眼能认出是最后一步的主操作。

### 2. 只有内容超出一屏时才吸底

- `__rlPlaceDock()` 每次重算时先估算「操作条回到文档流后的总高度」（吸底态 `scrollHeight` 含动态补的 `padding-bottom` 且不含操作条本身，需还原后再与 `clientHeight` 比较，避免收起明细后 padding 把页面撑高、操作条永远吸底），超过一屏才加 `.is-fixed` 吸底，同时按主区宽度对齐并动态设置 `padding-bottom`；收起后恢复文档流并移除 `padding-bottom`。
- 触发场景：展开「查看清洗明细与预览」、展开字段映射或标签体系、矮窗口（如 1366×700）。

### 3. 吸底时自动避让右下角浮钮

- 吸底状态下在应用文档与顶层文档中查找文案为「Manage app」且位于右下角的浮钮，把操作条 `bottom` 抬到浮钮上方（约 10px → 58px），并同步加大 `padding-bottom`，两者不重叠。
- 本地无该浮钮时保持 `bottom: 10px`。

### 4. 修复桥接脚本在重跑后失效

- Streamlit 每次重跑会重建桥接 iframe，旧 iframe 域注册的定时器会被销毁；此前用一次性标记做幂等，导致重跑后 `__rlPlaceDock()` 不再被调用。现改为每次注入都重新注册观察器 / resize / 600ms 定时器（函数幂等，重复注册无副作用），并让观察器、resize、定时器各自独立兜底。

## 实测结果

- **1440×900**：空态操作条 `static [792, 850]`、`scrollHeight == clientHeight == 900` 零滚动；展开清洗明细 → 自动吸底（`fixed`、`bottom: 10px`、`padding-bottom: 84px`）；叠加模拟「Manage app」浮钮 → 抬到 `bottom: 58px`、不重叠；收起明细 → 回到文档流、零滚动。
- **1366×700**：内容超出一屏 → 自动吸底；叠加浮钮 → 抬升不重叠；收起后仍保持吸底（内容仍超出）。
- **主流程回归**：粘贴 3 条 → 待分析态操作条 `static [698, 756]` 在首屏内、拖放卡隐藏、绿色回执与黄色胶囊正常 → 点「开始分析（3 条）」→ 落到看板顶部（`scrollTop = 0`）+ 成功提示 + 4 张 KPI；全程 0 `pageerror`。
- **测试**：`pytest` **97 passed**（无 Python 逻辑改动，仅样式与父页面脚本调整）。

## 素材与文档

- 重拍全部 24 张界面截图（1440×900）：`05-data-import.png`（操作条紧贴内容）、`06-clean-report.png` / `07-taxonomy.png`（溢出时吸底）、`21-paste-import.png`（待分析态操作条）。
- `docs/PRD.md` v2.4：Tab 2 操作条改为「按需吸底 + 浮钮避让」口径；README 同步交互亮点、版本与发布清单；`config.BUILD_TAG` / `_BUILD_TAG` 升至 `1.3.2`。

## 已知局限（如实声明）

- 浮钮避让依赖识别「Manage app」文案与右下角位置；若 Streamlit Cloud 调整文案或位置，可能不再抬升（但操作条默认在文档流内，常规视口下不受影响）。
- 一屏内恰好差几像素的临界视口会在「贴底」与「吸底」之间按 8px 容差判断。
