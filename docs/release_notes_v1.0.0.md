# ReviewLens v1.0.0 · 口碑透镜

> AI 用户口碑评论洞察工作台 —— 每条结论都能追到原文，每一步 AI 输出都能被校验。

发布日期：2026-12-15 ｜ 许可：MIT ｜ 演示视频：[docs/video/reviewlens-demo.mp4](https://github.com/Crystal-hub09/reviewlens/blob/main/docs/video/reviewlens-demo.mp4)（约 85 秒，带中文字幕）

![首屏看板](https://raw.githubusercontent.com/Crystal-hub09/reviewlens/main/docs/images/01-dashboard.png)

## 这个版本能做什么

- **四个功能区**（Streamlit 单栈，一条命令启动）：
  1. **核心看板**：有效评论数 / 整体好评率 / 高频主题 TOP1 / 最高发负面痛点 / 效率对比 5 张卡 + 环比与异常预警 + 四张 Plotly 交互图（环形图、主题排行、情感趋势含 7 日均线与异常标记、负面痛点排行）+ 高频观点摘要表 + 主题下钻原评与单条证据卡
  2. **数据与标签**：CSV 上传（UTF-8 / GB18030 自动识别）、字段映射、清洗报告（每步过滤条数、时间范围、脱敏）、开始分析（进度条与失败统计）、3 个场景固定标签体系（共 43 个标签，带定义与正反例）
  3. **溯源质检**：按主题 / 情感 / 低置信度筛选原评；60 条人工评测集一致率与混淆矩阵；抽检对比样例；`st.data_editor` 现场抽标 20 条实时算一致率；评论级 / 方面级 / 失败记录 CSV 导出
  4. **AI 行动中心**：口碑周报（整体概况 / TOP3 好评点 / TOP3 核心痛点 / 本周优化建议）、按确定性 `priority_score` 排序的改进任务清单（状态可改并持久化）、客服回复话术 / 产品需求描述 / 用户安抚文案、完整 Markdown 报告导出
- **三个内置场景**：影视短评（默认，66 条）、电商商品评论（49 条）、APP 用户反馈（46 条），各带合成示例数据与预计算看板，首屏秒开。
- **工程与可靠性**：
  - 分批抽取（每 20 条一批）→ Pydantic 校验 → 单条重试 1 次 → 失败跳过并记录原因；内容哈希缓存（SQLite）避免重复花钱
  - 无 `LLM_API_KEY` / 大模型全部失败时自动切换**规则降级引擎**并在页面显著标注「非大模型结果」；SQLite 不可写自动降级为内存存储
  - **数字先算好，LLM 只写文案**：周报 / 话术生成后做数字核验，出现输入之外的数字自动重试并回退模板
  - 61 个离线 pytest（含 6 个 AppTest 页面交互测试）+ GitHub Actions CI

## 评测结果（规则降级模式，本机未配置 LLM Key）

| 指标 | 结果 | 明细 |
|---|---|---|
| 评测集 | 60 条 | 影视短评示例数据，单标注者人工语义标注 |
| 情感一致率 | **96.7%** | 58 / 60 |
| 主题完全一致率 | **78.3%** | 47 / 60 |
| 主题命中率 | **97.1%** | 人工主题被 AI 覆盖比例 |
| 抽取失败跳过 | 0 条 | — |

> 以上为**规则降级引擎（不调用大模型）的下限表现**，可通过 `python scripts/eval_report.py` 复现，详见 [eval_report.md](https://github.com/Crystal-hub09/reviewlens/blob/main/docs/eval_report.md)。
> 配置 `LLM_API_KEY` 后执行 `python scripts/precompute_demo.py --scenario movie --force && python scripts/eval_report.py` 可用大模型结果刷新评测数字。

## 快速开始

```bash
git clone <repo-url> reviewlens && cd reviewlens
pip install -r requirements.txt
cp .env.example .env        # 填 LLM_API_KEY（不填也能以示例 / 规则降级模式完整运行）
python -m streamlit run app.py
```

Python 3.11+；本机验证环境：Python 3.13 / streamlit 1.68.0 / pandas 3.1.2 / plotly 7.2.0 / pydantic 2.14.4 / openai 3.69.1 / pytest 9.2.0。

## 已知局限

- 评测集为单标注者、60 条、基于合成示例数据，不代表真实业务分布；主题一致率按集合严格比较。
- `confidence` 为模型（或规则）自评，未经概率校准；规则模式置信度固定 ≤ 0.5。
- 规则降级模式仅保证无 Key 时可完整演示，不应当作正式分析结论。
- 不做爬虫、不做全网监控、不做多用户权限；上传数据仅在本地会话与 `data/app.db` 中处理。

## 致谢与参考

选题阶段调研了 GitHub 同类项目（mivlabs/review-insight-ai、mertcaralan/ai-review-analysis-pipeline、JiMeng888/hotel-opinion-analysis、shaosoyuan/app-review-insights、liangdabiao/easy-amazon-voc、siqi0719/review-analysis-agent 等），仅借鉴思路，未复制代码；对比见 [README](https://github.com/Crystal-hub09/reviewlens#与开源项目的区别)。
