"""自动生成本项目的 README 截图与 60–90 秒演示视频。

用 Playwright 驱动本机 Edge（无需登录），对运行中的 ReviewLens 页面做真实点击与滚动：
  python scripts/capture_assets.py --url http://localhost:8512 --mode all

输出：
  docs/images/01-dashboard.png ... 21-paste-import.png     （1440×900 静帧）
  docs/video/reviewlens-demo.mp4                             （1280×720，约 85 秒，带中文字幕条）

依赖（仅生成素材时需要，运行项目本身不需要）：
  pip install playwright imageio-ffmpeg -i https://mirrors.cloud.tencent.com/pypi/simple
本机已装 Edge 即可，不额外下载 Chromium；ffmpeg 使用 imageio-ffmpeg 自带二进制。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOT_DIR = ROOT / "docs" / "images"
VIDEO_DIR = ROOT / "docs" / "video"
RAW_DIR = VIDEO_DIR / "_raw"
EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

CAPTION_JS = """
(text) => {
  let el = document.getElementById('rl-caption');
  if (!el) {
    el = document.createElement('div');
    el.id = 'rl-caption';
    el.style.cssText = [
      'position:fixed', 'left:50%', 'bottom:26px', 'transform:translateX(-50%)',
      'max-width:1080px', 'width:max-content', 'z-index:999999',
      'background:rgba(17,24,39,0.88)', 'color:#fff', 'padding:12px 22px',
      'border-radius:10px', 'font:600 18px/1.5 "Microsoft YaHei",sans-serif',
      'letter-spacing:0.2px', 'box-shadow:0 8px 24px rgba(0,0,0,0.28)',
      'pointer-events:none', 'text-align:center', 'white-space:normal'
    ].join(';');
    document.body.appendChild(el);
  }
  el.style.opacity = text ? '1' : '0';
  el.textContent = text || '';
}
"""

HIDE_JS = """
() => {
  if (document.getElementById('rl-hide-style')) return;
  const st = document.createElement('style');
  st.id = 'rl-hide-style';
  st.textContent = [
    '[data-testid="stToolbar"]{display:none!important}',
    '[data-testid="stDecoration"]{display:none!important}',
    '[data-testid="stStatusWidget"]{display:none!important}',
    '[data-testid="stHeader"]{height:0!important;min-height:0!important}'
  ].join('\\n');
  document.head.appendChild(st);
}
"""


# ---------------------------------------------------------------------------
# 浏览器与页面辅助
# ---------------------------------------------------------------------------
def launch_browser(p, headless: bool = True):
    """优先用本机 Edge；失败则退回 Playwright 自带 Chromium。"""
    last_err = None
    candidates = [EDGE_PATH, r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
    for exe in candidates:
        if Path(exe).exists():
            try:
                return p.chromium.launch(executable_path=exe, headless=headless)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
    try:
        return p.chromium.launch(channel="msedge", headless=headless)
    except Exception as exc:  # noqa: BLE001
        last_err = exc
    try:
        return p.chromium.launch(headless=headless)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"无法启动浏览器：{last_err} / {exc}") from exc


def wait_ready(pg: Page, url: str, settle_ms: int = 2600) -> None:
    """打开页面并等到首屏 KPI 卡片出现、图表绘制完成。"""
    pg.goto(url, wait_until="domcontentloaded", timeout=45000)
    # 等 4 张 KPI 交互卡片与 4 张 Plotly 图都渲染出来
    pg.wait_for_function(
        "() => document.querySelectorAll('.rl-kpi').length >= 4"
        " && document.querySelectorAll('.js-plotly-plot').length >= 4",
        timeout=45000,
    )
    pg.wait_for_timeout(settle_ms)


def scroll_top(pg: Page, y: int) -> None:
    pg.evaluate(
        "(y) => { const m = document.querySelector('[data-testid=\"stMain\"]'); if (m) m.scrollTop = y; }",
        y,
    )
    pg.wait_for_timeout(350)


def scroll_height(pg: Page) -> int:
    return int(pg.evaluate("document.querySelector('[data-testid=\"stMain\"]').scrollHeight"))


def wheel_to(pg: Page, target_y: int, duration_ms: int = 2400, steps: int = 30) -> None:
    """用鼠标滚轮平滑滚动到目标位置，录屏观感自然。"""
    cur = int(pg.evaluate("document.querySelector('[data-testid=\"stMain\"]').scrollTop"))
    total = target_y - cur
    if abs(total) < 4:
        return
    pg.mouse.move(660, 380)
    for _ in range(steps):
        pg.mouse.wheel(0, total / steps)
        pg.wait_for_timeout(max(15, duration_ms // steps))


def click_nav(pg: Page, name: str) -> None:
    """点击主区横向导航（核心看板 / 数据导入 / 溯源质检 / AI 行动中心）。"""
    pg.locator(".st-key-nav").get_by_text(name, exact=True).click()
    pg.wait_for_timeout(2300)
    scroll_top(pg, 0)


def click_button(pg: Page, text: str, settle_ms: int = 1200) -> bool:
    """按可见文字点击按钮（兼容 Streamlit 的 button 角色）。"""
    try:
        btn = pg.locator("button").filter(has_text=text).first
        btn.scroll_into_view_if_needed(timeout=4000)
        btn.click(timeout=6000)
        pg.wait_for_timeout(settle_ms)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 点击按钮「{text}」失败：{str(exc)[:120]}")
        return False


def click_expander(pg: Page, text: str, settle_ms: int = 900) -> bool:
    try:
        node = pg.get_by_text(text, exact=False).first
        node.scroll_into_view_if_needed(timeout=4000)
        node.click(timeout=6000)
        pg.wait_for_timeout(settle_ms)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 展开「{text}」失败：{str(exc)[:120]}")
        return False


def l5_open(pg: Page):
    """返回 L5 原文依据折叠面板当前的展开状态；找不到面板返回 None。"""
    return pg.evaluate(
        """() => {
            const ds = [...document.querySelectorAll('details')];
            const d = ds.find(el => (el.innerText || '').includes('展开主题页签与评论明细'));
            return d ? d.open : null;
        }"""
    )


def open_l5(pg: Page) -> bool:
    """v1.3 起 L5「原文依据与评论明细」默认折叠：截图 / 录制前需要先展开（幂等）。"""
    try:
        state = l5_open(pg)
        if state is False:
            pg.get_by_text("展开主题页签与评论明细", exact=False).first.click(timeout=4000)
            pg.wait_for_timeout(900)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 展开 L5 原文依据失败：{str(exc)[:120]}")
        return False


def open_topic_drawer(pg: Page, topic: str = "节奏") -> bool:
    """在全局筛选条的主题下拉里选中一个主题，触发右侧主题洞察抽屉。"""
    try:
        scroll_top(pg, 0)
        pg.wait_for_timeout(350)
        box = pg.locator(".st-key-dash_topic").first
        box.scroll_into_view_if_needed(timeout=3000)
        pg.wait_for_timeout(250)
        box.click(timeout=4000)
        pg.wait_for_timeout(600)
        pg.locator('[role="option"]').filter(has_text=topic).first.click(timeout=4000)
        pg.wait_for_timeout(2600)
        return pg.locator(".st-key-drawer_panel").count() > 0
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 打开主题抽屉「{topic}」失败：{str(exc)[:120]}")
        return False


def close_topic_drawer(pg: Page) -> None:
    """点击抽屉右上「收起详情」，并把主题筛选恢复为「全部主题」。"""
    try:
        btn = pg.locator(".st-key-drawer_close button").first
        btn.click(timeout=4000)
        pg.wait_for_timeout(1600)
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 关闭主题抽屉失败：{str(exc)[:120]}")


def _metric_value(pg: Page) -> str:
    """读取第一张 KPI 交互卡片（有效评论数）的数值文本，如「66条」。"""
    return str(pg.evaluate("() => document.querySelector('.rl-kpi-value')?.textContent || ''")).strip()


def _demo_counts() -> dict[str, int]:
    """从示例 CSV 行数得到各场景有效条数（未清洗前条数=示例数据全部有效条数）。"""
    cfg = json.loads((ROOT / "config" / "scenario.json").read_text(encoding="utf-8"))
    out: dict[str, int] = {}
    for key, val in cfg["scenarios"].items():
        with (ROOT / val["demo_csv"]).open(encoding="utf-8-sig") as fh:
            out[key] = sum(1 for _ in fh) - 1
    return out


def switch_scenario(pg: Page, name: str, expect: str | None = None) -> bool:
    """切换顶部「场景预设」下拉框（selectbox 顺序：0 主题展示数量、1 场景预设）。

    滚动后 Streamlit 下拉偶发点不开，这里做“立即归顶 + 打开校验 + 结果校验”的重试。
    """
    for attempt in range(3):
        try:
            scroll_top(pg, 0)
            pg.wait_for_timeout(350)
            sel = pg.locator('[data-testid="stSelectbox"]').nth(1)
            sel.scroll_into_view_if_needed(timeout=3000)
            pg.wait_for_timeout(300)
            sel.click(timeout=5000)
            pg.wait_for_timeout(600)
            opts = pg.locator('[role="option"]')
            if opts.count() == 0:
                sel.click(timeout=5000)
                pg.wait_for_timeout(700)
                opts = pg.locator('[role="option"]')
            if opts.count() == 0:
                continue
            opts.filter(has_text=name).first.click(timeout=5000)
            pg.wait_for_timeout(2400)
            cur = _metric_value(pg)
            if expect is None or expect.replace(" ", "") in cur.replace(" ", ""):
                return True
            print(f"  [warn] 切换场景「{name}」后指标为 {cur!r}（期望含 {expect!r}），第 {attempt + 1} 次重试")
        except Exception as exc:  # noqa: BLE001
            print(f"  [warn] 切换场景「{name}」失败：{str(exc)[:120]}")
            try:
                pg.keyboard.press("Escape")
            except Exception:  # noqa: BLE001
                pass
            pg.wait_for_timeout(400)
    return False



def _text_target_y(pg: Page, text: str, offset: int = 130):
    return pg.evaluate(
        """([t, off]) => {
            const m = document.querySelector('[data-testid="stMain"]');
            if (!m) return null;
            const nodes = [...m.querySelectorAll('h1,h2,h3,h4,h5,p,span')];
            let el = nodes.find(e => (e.textContent || '').trim().startsWith(t));
            if (!el) el = nodes.find(e => (e.textContent || '').trim().includes(t));
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return Math.max(0, m.scrollTop + r.top - off);
        }""",
        [text, offset],
    )


def _sel_target_y(pg: Page, selector: str, offset: int = 130):
    return pg.evaluate(
        """([sel, off]) => {
            const m = document.querySelector('[data-testid="stMain"]');
            const el = document.querySelector(sel);
            if (!el || !m) return null;
            const r = el.getBoundingClientRect();
            return Math.max(0, m.scrollTop + r.top - off);
        }""",
        [selector, offset],
    )


def scroll_text_to_top(pg: Page, text: str, offset: int = 130) -> bool:
    """把包含 text 的元素滚动到视口顶部附近（避免标题紧贴边缘）。"""
    y = _text_target_y(pg, text, offset)
    if y is None:
        print(f"  [warn] 定位「{text}」失败")
        return False
    scroll_top(pg, int(y))
    return True


def scroll_sel_to_top(pg: Page, selector: str, offset: int = 130) -> bool:
    y = _sel_target_y(pg, selector, offset)
    if y is None:
        print(f"  [warn] 定位 {selector} 失败")
        return False
    scroll_top(pg, int(y))
    return True


def wheel_to_text(pg: Page, text: str, offset: int = 130, duration_ms: int = 1400, steps: int = 24) -> bool:
    y = _text_target_y(pg, text, offset)
    if y is None:
        print(f"  [warn] 平滑定位「{text}」失败")
        return False
    wheel_to(pg, int(y), duration_ms, steps)
    return True


def wheel_to_sel(pg: Page, selector: str, offset: int = 130, duration_ms: int = 1400, steps: int = 24) -> bool:
    y = _sel_target_y(pg, selector, offset)
    if y is None:
        print(f"  [warn] 平滑定位 {selector} 失败")
        return False
    wheel_to(pg, int(y), duration_ms, steps)
    return True


def caption(pg: Page, text: str) -> None:
    pg.evaluate(CAPTION_JS, text)


# ---------------------------------------------------------------------------
# 1) 静帧截图
# ---------------------------------------------------------------------------
def capture_screenshots(url: str) -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = launch_browser(p)
        pg = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        wait_ready(pg, url)
        pg.evaluate(HIDE_JS)

        def shot(name: str) -> None:
            pg.wait_for_timeout(500)
            path = SHOT_DIR / name
            pg.screenshot(path=str(path), full_page=False)
            print("  saved", path.relative_to(ROOT), f"{path.stat().st_size // 1024}KB")

        # 01-04 核心看板
        scroll_top(pg, 0)
        shot("01-dashboard.png")

        scroll_text_to_top(pg, "情感占比", offset=45)
        shot("02-dashboard-charts.png")

        # 全页长图：Streamlit 主区内部滚动，full_page 截不到，改为临时放大视口
        full_h = scroll_height(pg) + 90
        pg.set_viewport_size({"width": 1440, "height": full_h})
        pg.wait_for_timeout(1200)
        scroll_top(pg, 0)
        pg.screenshot(path=str(SHOT_DIR / "03-dashboard-full.png"), full_page=False)
        print("  saved docs/images/03-dashboard-full.png", f"h={full_h}")
        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.wait_for_timeout(1000)

        # v1.3 L1 洞察摘要 + L3 业务优先级列表 + 右侧主题抽屉
        scroll_sel_to_top(pg, ".st-key-sec_insight", 120)
        shot("22-insight-priority.png")
        scroll_sel_to_top(pg, ".st-key-sec_priority", 40)
        shot("23-priority-list.png")
        if open_topic_drawer(pg, "节奏"):
            scroll_sel_to_top(pg, ".st-key-sec_priority", 40)
            pg.wait_for_timeout(500)
            shot("24-topic-drawer.png")
            close_topic_drawer(pg)
        else:
            print("  [warn] 未打开主题抽屉，跳过 24-topic-drawer.png")

        open_l5(pg)
        scroll_text_to_top(pg, "原文依据与评论明细", offset=50)
        shot("04-drilldown.png")

        # 15 全局筛选联动：点击环形图「负向」图例 → 命中计数与筛选标签、图表与表格同步
        scroll_top(pg, 0)
        pg.locator('.st-key-pie_leg_negative button').first.click()
        pg.wait_for_timeout(2400)
        scroll_sel_to_top(pg, ".st-key-dash_filter_card", 150)
        shot("15-dashboard-filtered.png")

        # 16 表格交互：清除筛选 → 按负面数排序 → 首行内联展开原文片段
        pg.locator('.st-key-chip_clear_all button').first.click()
        pg.wait_for_timeout(2300)
        scroll_text_to_top(pg, "高频观点摘要", 95)
        pg.wait_for_timeout(500)
        pg.locator('#rl-summary-table button.rl-sort[data-sort="negative"]').click()
        pg.wait_for_timeout(500)
        pg.locator('#rl-summary-table tr.rl-row-main').first.click()
        pg.wait_for_timeout(700)
        scroll_text_to_top(pg, "高频观点摘要", 50)
        shot("16-summary-table-interaction.png")

        # 17-18 关键词搜索：筛选条命中 + 原文蓝色高亮
        scroll_sel_to_top(pg, ".st-key-dash_filter_card", 155)
        inp = pg.locator(".st-key-dash_keyword input")
        inp.fill("节奏")
        inp.press("Enter")
        pg.wait_for_timeout(3000)
        scroll_sel_to_top(pg, ".st-key-dash_filter_card", 155)
        hit_txt = pg.locator(".rl-filter-count").inner_text()
        print(f"  keyword hit: {hit_txt!r}, marks={pg.locator('mark.rl-kw').count()}")
        shot("17-keyword-search.png")
        open_l5(pg)
        scroll_text_to_top(pg, "原文依据与评论明细", 50)
        shot("18-keyword-highlight.png")
        pg.locator(".st-key-chip_remove_keyword button").first.click()
        pg.wait_for_timeout(2400)

        # 19 周期对比：当前期 vs 基准期（默认最近 7 天 vs 前 7 天）
        scroll_sel_to_top(pg, ".st-key-sec_compare", 12)
        shot("19-period-compare.png")

        # 05-07 数据导入工作台（单屏：页头 + 拖放卡 + 识别摘要 + 吸底操作条）
        click_nav(pg, "数据导入")
        shot("05-data-import.png")

        click_expander(pg, "查看清洗明细与预览")
        pg.wait_for_timeout(700)
        scroll_text_to_top(pg, "清洗检查", offset=150)
        shot("06-clean-report.png")
        click_expander(pg, "查看清洗明细与预览")
        pg.wait_for_timeout(500)

        click_expander(pg, "查看当前场景的标签体系")
        pg.wait_for_timeout(600)
        scroll_top(pg, scroll_height(pg))
        shot("07-taxonomy.png")

        # 08-10 溯源质检
        click_nav(pg, "溯源质检")
        scroll_top(pg, 0)
        shot("08-quality-eval.png")

        click_expander(pg, "混淆矩阵（行 = 人工标注，列 = AI 判定）")
        click_expander(pg, "抽检对比样例")
        pg.wait_for_timeout(600)
        scroll_text_to_top(pg, "质量校验", 50)
        pg.wait_for_timeout(400)
        shot("09-confusion-sample.png")

        scroll_text_to_top(pg, "现场抽标（随机 20 条", 50)
        shot("10-live-label.png")

        # 20 人工校准：保存一条低置信评论的校准 → 已校准提示 + JSONL 导出按钮 → 撤销恢复
        scroll_text_to_top(pg, "人工校准（修正 AI 误判", 50)
        pg.locator('[class*="st-key-calib_sent_"]').get_by_text("负向", exact=True).first.click()
        pg.wait_for_timeout(500)
        pg.locator('[class*="st-key-calib_save_"] button').first.click()
        pg.wait_for_timeout(2800)
        scroll_text_to_top(pg, "人工校准（修正 AI 误判", 50)
        pg.wait_for_timeout(500)
        body = pg.locator('[data-testid="stMain"]').inner_text()
        print("  calibration saved:", "已校准 1 条" in body, "| JSONL:", "导出校准样本 JSONL" in body)
        shot("20-manual-calibration.png")
        pg.locator('[class*="st-key-calib_reset_"] button').first.click()
        pg.wait_for_timeout(2500)
        print("  calibration revoked:", "已校准 1 条" not in pg.locator('[data-testid="stMain"]').inner_text())

        # 11-14 AI 行动中心
        click_nav(pg, "AI 行动中心")
        shot("11-actions-top.png")

        click_button(pg, "一键生成口碑周报", settle_ms=2200)
        pg.wait_for_timeout(600)
        # 周报正文在按钮下方，滚动使其完整可见
        scroll_text_to_top(pg, "整体口碑概况", offset=140)
        shot("12-weekly-report.png")

        click_button(pg, "生成客服统一回复话术", settle_ms=2000)
        box2 = pg.get_by_text("客服统一回复话术", exact=False).last
        try:
            box2.scroll_into_view_if_needed(timeout=4000)
            pg.wait_for_timeout(400)
        except Exception:  # noqa: BLE001
            pass
        shot("13-action-copy.png")

        click_expander(pg, "预览报告（Markdown 渲染）", settle_ms=800)
        scroll_text_to_top(pg, "完整报告导出", offset=150)
        shot("14-report-preview.png")

        # 21 数据接入扩展：粘贴评论文本快速试跑（每行一条，自动编号与字段映射）
        click_nav(pg, "数据导入")
        pg.locator(".st-key-import_paste_toggle button").first.click()
        pg.wait_for_timeout(800)
        ta = pg.locator(".st-key-paste_text textarea")
        ta.fill("节奏紧凑，演员在线，推荐。\n剧情逻辑混乱，结尾太仓促了。\n画面很美，但节奏偏慢。")
        pg.locator(".st-key-btn_import_paste button").first.click()
        pg.wait_for_timeout(3000)
        body = pg.locator('[data-testid="stMain"]').inner_text()
        print("  paste import:", "待分析 · 尚未替换看板" in body and "粘贴文本" in body)
        shot("21-paste-import.png")

        browser.close()


# ---------------------------------------------------------------------------
# 2) 演示视频（webm → mp4）
# ---------------------------------------------------------------------------
def capture_video(url: str, keep_raw: bool = False) -> Path:
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    if RAW_DIR.exists():
        shutil.rmtree(RAW_DIR)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    t_create = time.time()
    t_ready = t_create
    t_end = t_create
    with sync_playwright() as p:
        browser = launch_browser(p)
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 720},
            record_video_dir=str(RAW_DIR),
            record_video_size={"width": 1280, "height": 720},
        )
        pg = ctx.new_page()
        wait_ready(pg, url, settle_ms=3200)
        pg.evaluate(HIDE_JS)
        t_ready = time.time()
        print(f"  page ready in {t_ready - t_create:.1f}s, recording scripted demo ...")

        def cap(text: str, hold_ms: int = 300) -> None:
            caption(pg, text)
            pg.wait_for_timeout(hold_ms)

        # 0–2s 标题
        cap("ReviewLens · 口碑透镜 —— AI 用户口碑评论洞察工作台（Python + Streamlit + LLM API + SQLite）", 1400)
        # 看板总览
        cap("首屏核心看板：可点击 KPI 卡片 / 全局筛选条（情感 · 主题 · 关键词 · 时间）/ 环比与异常预警 / 四张交互图", 400)
        cap("顶部蓝色状态条明确标注「示例数据 · 当前看的不是你的评论」，一键直达数据导入工作台", 900)
        wheel_to(pg, 660, 1600)
        pg.wait_for_timeout(600)

        # 关键词搜索：过滤 + 蓝色高亮
        cap("全文关键词搜索：输入「节奏」，多词用空格分隔（同时包含）；命中条数与筛选标签即时显示", 450)
        kw_inp = pg.locator(".st-key-dash_keyword input")
        kw_inp.fill("节奏")
        kw_inp.press("Enter")
        pg.wait_for_timeout(2600)
        cap("命中 7 / 99 条：主题排行、负面痛点、摘要表与原文同步过滤，图表标注「当前筛选口径」", 1100)
        open_l5(pg)
        wheel_to_text(pg, "原文依据与评论明细", offset=110, duration_ms=1400, steps=22)
        pg.wait_for_timeout(300)
        cap("原文中搜索词蓝色高亮、主题证据黄色高亮；可与主题页签、情感筛选叠加过滤", 1050)
        wheel_to_sel(pg, ".st-key-dash_filter_card", offset=170, duration_ms=1000, steps=16)
        pg.wait_for_timeout(200)
        pg.locator(".st-key-chip_remove_keyword button").first.click()
        pg.wait_for_timeout(2200)
        cap("点筛选标签的 × 或「清除全部」即可恢复：筛选只是视图联动，不重跑抽取", 750)
        pg.wait_for_timeout(300)

        # 全局筛选联动：环形图图例 → 过滤全页
        cap("点击环形图「负向」图例 → 全局筛选情感：命中 27 / 99，主题排行、痛点、摘要表与原文同步过滤", 450)
        pg.locator('.st-key-pie_leg_negative button').first.click()
        pg.wait_for_timeout(2200)
        scroll_text_to_top(pg, "高频观点摘要", offset=130)
        pg.wait_for_timeout(600)
        cap("筛选标签可单个移除或一键清除；情感占比与趋势保持全量口径并在图注中注明", 950)
        pg.locator('.st-key-chip_clear_all button').first.click()
        pg.wait_for_timeout(300)
        cap("清除后恢复 99 / 99 条", 750)
        pg.wait_for_timeout(450)

        # KPI 卡片点击：平滑滚动 + 高亮
        scroll_top(pg, 0)
        pg.wait_for_timeout(300)
        cap("点击 KPI 卡片：平滑滚动到对应模块并高亮（高频主题 TOP1 → 主题提及量排行）", 500)
        pg.locator('.rl-kpi[data-scroll="sec_themes"]').click()
        pg.wait_for_timeout(1400)

        # 周期对比：当前期 vs 基准期
        wheel_to_text(pg, "周期对比", offset=110, duration_ms=1100, steps=18)
        pg.wait_for_timeout(200)
        cap("周期对比：设当前期与基准期，自动判定口碑走弱 / 改善 / 持平，列出负面增加与减少主题，并写入报告", 1400)

        # 摘要表交互：排序 / 行内展开
        wheel_to_text(pg, "高频观点摘要", offset=110, duration_ms=800, steps=12)
        pg.wait_for_timeout(200)
        cap("高频观点摘要表：表头点击排序、拖拽列宽、点击行内联展开原文片段与证据高亮", 450)
        pg.locator('#rl-summary-table tr.rl-row-main').first.click()
        pg.wait_for_timeout(1050)

        # 原文依据：主题 Tab + 复制 + 分页
        cap("原文依据：横向主题 Tab 切换，逐条评论分页浏览并支持一键复制原文", 350)
        wheel_to(pg, scroll_height(pg), 1650)
        pg.wait_for_timeout(850)

        # 数据导入工作台：上传 / 粘贴 → 自动识别 → 吸底「开始分析」
        cap("数据导入：单屏工作台 —— 上传 CSV / Excel 或粘贴文本，字段映射与清洗结果自动识别，「开始分析」紧随内容、溢出时自动吸底", 400)
        click_nav(pg, "数据导入")
        pg.wait_for_timeout(550)
        pg.locator(".st-key-import_paste_toggle button").first.click()
        pg.wait_for_timeout(550)
        ta = pg.locator(".st-key-paste_text textarea")
        ta.fill("节奏紧凑，演员在线，推荐。\n剧情逻辑混乱，结尾太仓促了。\n画面很美，但节奏偏慢。")
        pg.wait_for_timeout(450)
        cap("没有现成 CSV？粘贴文本（每行一条，自动编号 P0001…），自动匹配字段并给出清洗摘要", 950)
        pg.locator(".st-key-btn_import_paste button").first.click()
        pg.wait_for_timeout(1800)
        cap("上传 / 粘贴后先进入「待分析」态：核对摘要后点吸底的「开始分析」才会替换看板，也可随时取消", 1200)

        # 开始分析（规则降级即时完成）
        cap("点击「开始分析」：每 20 条一批 → Pydantic 校验 → 单条重试 1 次 → 失败跳过；无 Key 自动规则降级", 400)
        click_button(pg, "开始分析", settle_ms=2400)
        pg.wait_for_timeout(550)

        # 溯源质检
        cap("溯源质检：60 条人工标注评测集 → 情感一致率 96.7% / 主题完全一致率 78.3% / 主题命中率 97.1%", 400)
        click_nav(pg, "溯源质检")
        pg.wait_for_timeout(550)
        scroll_text_to_top(pg, "质量校验", offset=110)
        pg.wait_for_timeout(300)
        click_expander(pg, "混淆矩阵（行 = 人工标注，列 = AI 判定）", settle_ms=550)
        click_expander(pg, "抽检对比样例", settle_ms=550)
        wheel_to_text(pg, "混淆矩阵（行 = 人工标注，列 = AI 判定）", offset=150, duration_ms=1000, steps=16)
        pg.wait_for_timeout(300)
        cap("混淆矩阵 + 抽检对比样例：每条不一致都能看到原文；现场抽标 20 条可实时计算一致率", 1050)

        # 人工校准：修正误判 → 全局重算 → 导出 JSONL → 撤销恢复
        wheel_to_text(pg, "人工校准（修正 AI 误判", offset=110, duration_ms=1050, steps=16)
        pg.wait_for_timeout(250)
        cap("人工校准：修正单条 AI 误判的情感 / 主题，保存后 KPI、图表、摘要与原文全局重算并持久化", 1050)
        pg.locator('[class*="st-key-calib_sent_"]').get_by_text("负向", exact=True).first.click()
        pg.wait_for_timeout(400)
        pg.locator('[class*="st-key-calib_save_"] button').first.click()
        pg.wait_for_timeout(2500)
        scroll_text_to_top(pg, "人工校准（修正 AI 误判", offset=110)
        pg.wait_for_timeout(300)
        cap("已保存校准，可导出校准样本 JSONL（原文 + AI 判定 + 人工判定）作为 Few-Shot 反馈样本", 1150)
        pg.locator('[class*="st-key-calib_reset_"] button').first.click()
        pg.wait_for_timeout(2200)
        cap("撤销校准立即恢复原始 AI 结果：人工复核形成闭环，不修改原始抽取记录", 750)
        pg.wait_for_timeout(200)

        # AI 行动中心
        cap("AI 行动中心：一键生成口碑周报（数字全部由代码算好，LLM 只负责写结论，禁止编造）", 400)
        click_nav(pg, "AI 行动中心")
        pg.wait_for_timeout(600)
        click_button(pg, "一键生成口碑周报", settle_ms=1600)
        pg.wait_for_timeout(200)
        scroll_text_to_top(pg, "整体口碑概况", offset=120)
        pg.wait_for_timeout(1300)

        # 任务清单与话术
        cap("改进任务清单按 priority_score 排序，状态可改并落库；再按痛点主题一键生成客服话术 / 需求描述 / 安抚文案", 400)
        wheel_to(pg, 1150, 1200)
        pg.wait_for_timeout(450)
        click_button(pg, "生成客服统一回复话术", settle_ms=1100)
        pg.wait_for_timeout(450)

        # 导出与片尾
        cap("导出完整 Markdown 报告（看板结论 + 周期对比 + 行动中心 + 数据附录），以及评论 / 任务 / 校准样本", 400)
        wheel_to(pg, scroll_height(pg), 1450)
        pg.wait_for_timeout(1000)
        cap("ReviewLens · 可本地运行，也可一键部署 Streamlit Cloud —— 每个数字可回溯，每一步 AI 输出可校验", 1700)

        t_end = time.time()
        video = pg.video
        ctx.close()
        raw_path = Path(video.path()) if video else None
        browser.close()

    if raw_path is None or not raw_path.exists():
        raise RuntimeError("未生成录屏文件（Playwright 视频录制失败）")
    webm_out = VIDEO_DIR / "reviewlens-demo.webm"
    shutil.move(str(raw_path), str(webm_out))
    shutil.rmtree(RAW_DIR, ignore_errors=True)

    # 去掉页面加载与收尾的多余片段，转 H.264 MP4
    try:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        start = max(0.0, t_ready - t_create + 0.3)
        dur = max(10.0, (t_end - t_ready) + 0.6)
        mp4_out = VIDEO_DIR / "reviewlens-demo.mp4"
        cmd = [
            ffmpeg, "-y", "-loglevel", "error",
            "-ss", f"{start:.2f}", "-t", f"{dur:.2f}",
            "-i", str(webm_out),
            "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "25",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(mp4_out),
        ]
        subprocess.run(cmd, check=True, timeout=600)
        info = {
            "recorded_at": datetime.now().isoformat(timespec="seconds"),
            "page_ready_elapsed_s": round(start, 2),
            "demo_duration_s": round(dur, 2),
            "video_duration_s": round(dur, 1),
            "size_mb": round(mp4_out.stat().st_size / 1024 / 1024, 2),
        }
        (VIDEO_DIR / "timings.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print("  saved", mp4_out.relative_to(ROOT), info["size_mb"], "MB")
        if not keep_raw:
            webm_out.unlink(missing_ok=True)
        return mp4_out
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] MP4 转码失败（保留 webm）：{str(exc)[:160]}")
        return webm_out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8512")
    ap.add_argument("--mode", choices=["shots", "video", "all"], default="all")
    ap.add_argument("--keep-raw", action="store_true")
    args = ap.parse_args()

    if args.mode in ("shots", "all"):
        print("[1/2] 截取静帧 ...")
        capture_screenshots(args.url)
    if args.mode in ("video", "all"):
        print("[2/2] 录制演示视频 ...")
        capture_video(args.url, keep_raw=args.keep_raw)
    return 0


if __name__ == "__main__":
    sys.exit(main())
