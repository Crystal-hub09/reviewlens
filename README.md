# ReviewLens · 口碑透镜

> AI 用户口碑评论洞察工作台 —— 每条结论都能追到原文，每一步 AI 输出都能被校验。

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.37%2B-FF4B4B.svg)](https://streamlit.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/status-v0.1%20in%20progress-orange.svg)](#roadmap)

> 🚧 **开发中**：PRD v2.0 已定稿（[docs/PRD.md](docs/PRD.md)），按 5 天计划推进；下列「计划功能」在 v1.0 完成前会逐项打勾。

## 这是什么

导入一批用户评论（CSV 或内置示例），ReviewLens 自动完成：

1. **数据清洗与治理**：去重、脱敏、清洗报告
2. **AI 结构化抽取**：固定标签体系下的「方面级」情感分析，每条结果带原文证据与置信度
3. **核心洞察看板**：情感占比、主题排行、情感趋势、负面痛点、环比与异常预警
4. **可追溯与可评测**：任意指标下钻原文；60 条人工标注评测集 + 混淆矩阵 + 页面现场抽标
5. **AI 行动中心**：一键生成口碑周报、带优先级的改进任务清单、客服/产品/安抚话术，导出 Markdown 报告

内置三个场景：**影视短评**（默认）、**电商商品评论**、**APP 用户反馈**。

## 为什么值得看

- **不编数字**：所有统计由 pandas / SQL 算好，LLM 只做逐条抽取和基于给定数据的文案生成。
- **不黑屏**：默认示例数据预计算首屏秒开；没有 API Key 时自动切换规则降级模式并明确标注。
- **敢公开误差**：附带人工标注评测集与一致率、混淆矩阵；支持面试官现场抽标 20 条即时验证。

## 开发进度

- [x] **Day 1** 仓库脚手架与 PRD v2.0；3 场景固定标签体系（43 个标签）；3 套合成示例数据；数据导入、字段映射、清洗报告；4 Tab 页面骨架；14 个 pytest 全绿
- [x] **Day 2** 抽取管线（Pydantic 校验 / 单条重试 / 失败跳过 / SQLite 缓存与内存降级）、规则降级引擎、3 套预计算示例结果；30 个 pytest 全绿
- [ ] Day 3 核心看板（KPI / 四图 / 观点摘要 / 原文下钻 / 环比与异常预警）
- [ ] Day 4 溯源质检（一致率 / 混淆矩阵 / 现场抽标）与 AI 行动中心（周报 / 任务 / 话术 / 报告导出）
- [ ] Day 5 测试与 CI、README 定稿、演示视频、在线 Demo

## 计划功能（v1.0）

- [ ] 核心看板（KPI / 四图 / 观点摘要 / 原文下钻）
- [ ] 数据上传、字段映射、清洗报告
- [ ] 固定标签体系 + 方面级抽取 + 置信度
- [ ] 溯源质检（一致率 / 混淆矩阵 / 现场抽标）
- [ ] AI 行动中心（周报 / 任务清单 / 话术 / 报告导出）
- [ ] 无 Key 规则降级模式
- [ ] 测试 + CI + 在线 Demo + 演示视频

## 快速开始

```bash
git clone <repo-url> reviewlens && cd reviewlens
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env      # 填入 LLM_API_KEY（不填也能以示例/降级模式运行）
streamlit run app.py
```

## 文档

- 产品需求与口径：[docs/PRD.md](docs/PRD.md)

## 数据与合规

示例数据为**合成数据**，仅用于演示；`golden_labels.csv` 为人工标注，供评测复现。参考的开源项目仅借鉴思路，未复制其代码（详见最终版 README 的竞品对标一节）。

## License

[MIT](LICENSE)
