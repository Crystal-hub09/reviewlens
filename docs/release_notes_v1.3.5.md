# v1.3.5 发布说明 · 云端热更新缓存自愈修复

> 发布日期：2026-12-16 ｜ 基于 v1.3.4

## 一、问题

v1.3.4 发布后，Streamlit Cloud 在线应用报：

```
ImportError
File "/mount/src/reviewlens/app.py", line 76, in <module>
    from decision import (
```

本地 `pytest` 全绿、全新进程也正常，问题只出现在 Streamlit Cloud 的**常驻热进程**：代码更新后进程里仍缓存旧版本地模块。`app.py` 顶部的缓存自愈逻辑会按 `BUILD_TAG` 比对后弹出旧模块，但 `_LOCAL_MODULES` 清单**遗漏了 `decision`**——v1.3.0 时它首次随进程启动被导入，v1.3.1–v1.3.3 未改其导出，所以旧 `decision` 缓存一直被沿用；v1.3.4 首次新增 `takeaway_*` 后便命中旧缓存报错。

## 二、修复

- `app.py`：`_LOCAL_MODULES` 补入 `decision`（现共 15 个本地模块，覆盖根目录除入口 `app.py` 外的全部 `.py`）；`_BUILD_TAG` 与 `config.BUILD_TAG` 同步升至 `1.3.5`，线上热进程下次运行即弹出全部本地模块并从最新源码重导入。
- `tests/test_content.py`：新增 `test_cache_self_heal_list_covers_every_local_module`，用 AST 读取 `app.py` 的 `_LOCAL_MODULES` 与 `_BUILD_TAG`，断言清单与根目录本地模块集合完全一致（不多不少）、构建标记与 `config.BUILD_TAG` 相等，从测试层杜绝再次遗漏。
- 文档：README 顶部突出显示修复说明，PRD 升至 v2.7，测试计数同步为 101。

## 三、验证

- `pytest`：**101 passed**（新增 1 项回归测试）。
- 线上复验：https://reviewlens-xne7vpyvtgin4oklg5agse.streamlit.app/ 首页正常渲染，四张图的「结论」句、趋势图「整体基线 27.3%」、优先级分母与基线对比均可见，`pageerror` 为 0。
