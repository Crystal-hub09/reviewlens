"""数据校验与清洗：CSV 解析、字段映射、文本清洗、脱敏、去重、清洗报告。

本模块只做确定性计算，不调用任何 LLM；所有函数均可被单元测试直接调用。
"""

from __future__ import annotations

import html
import io
import re
from pathlib import Path

import pandas as pd

from config import ROOT, load_scenario_config

NO_COLUMN = "（不使用）"
REQUIRED_FIELDS = ["content"]

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
INVISIBLE_RE = re.compile(r"[\u200b-\u200f\ufeff]")

_FIELD_ALIASES = {
    "content": ["content", "评论内容", "评论", "评价内容", "评价", "内容", "review", "comment", "text"],
    "date": ["date", "评论时间", "时间", "日期", "created_at", "time", "published_at"],
    "rating": ["rating", "评分", "星级", "score", "star", "stars"],
    "likes": ["likes", "点赞数", "点赞", "like_count", "helpful", "thumbs_up"],
    "review_id": ["review_id", "评论id", "评论id", "id", "comment_id", "reviewid"],
}


class CleaningError(ValueError):
    """面向用户的中文清洗错误（UI 直接展示 message）。"""


def normalize_text(text: object) -> str:
    """清掉 HTML、URL、零宽字符，统一空白；不做语义改写。"""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    s = str(text)
    s = html.unescape(s)
    s = TAG_RE.sub(" ", s)
    s = URL_RE.sub(" ", s)
    s = s.replace("\u3000", " ")
    s = INVISIBLE_RE.sub("", s)
    s = SPACE_RE.sub(" ", s)
    return s.strip()


def mask_pii(text: str) -> str:
    """手机号、邮箱打码，避免把个人信息送进 LLM 或导出文件。"""
    text = PHONE_RE.sub(lambda m: m.group(1)[:3] + "****" + m.group(1)[-4:], text)
    text = EMAIL_RE.sub("***@***", text)
    return text


def read_csv_bytes(data: bytes) -> pd.DataFrame:
    """按 UTF-8-SIG → UTF-8 → GB18030 依次尝试解析上传的 CSV。"""
    if not data:
        raise CleaningError("文件内容为空，请重新选择 CSV 文件。")
    df: pd.DataFrame | None = None
    last_err: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            df = pd.read_csv(io.BytesIO(data), encoding=encoding)
            break
        except UnicodeDecodeError as err:
            last_err = err
            continue
        except pd.errors.EmptyDataError as err:
            raise CleaningError("CSV 文件是空的，请检查后重新上传。") from err
        except pd.errors.ParserError as err:
            raise CleaningError("CSV 格式解析失败，请确认是标准逗号分隔的 CSV 文件。") from err
    if df is None:
        raise CleaningError("无法识别文件编码（支持 UTF-8 / GB18030），请另存为 CSV 后重试。") from last_err
    if df.empty:
        raise CleaningError("CSV 中没有数据行，请检查后重新上传。")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def read_excel_bytes(data: bytes) -> pd.DataFrame:
    """解析上传的 Excel(.xlsx) 第一个工作表；第一行作为表头，列名去首尾空白。"""
    if not data:
        raise CleaningError("文件内容为空，请重新选择 Excel 文件。")
    try:
        df = pd.read_excel(io.BytesIO(data), sheet_name=0, dtype=object, engine="openpyxl")
    except ImportError as err:
        raise CleaningError("缺少 openpyxl 依赖，无法解析 Excel；请改用 CSV 或安装 requirements.txt 依赖。") from err
    except Exception as err:  # noqa: BLE001 - 第三方解析异常统一转中文提示
        raise CleaningError("Excel 解析失败，请确认是有效的 .xlsx 文件且第一行为表头。") from err
    if df is None or df.empty:
        raise CleaningError("Excel 中没有数据行，请检查后重新上传。")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def text_to_dataframe(text: str) -> pd.DataFrame:
    """把「每行一条评论」的粘贴文本转成评论表（自动生成评论ID，内容列名可被字段映射识别）。"""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.strip():
        raise CleaningError("粘贴内容为空，请每行粘贴一条评论后重试。")
    lines = [line.strip() for line in raw.split("\n") if line.strip()]
    if not lines:
        raise CleaningError("粘贴内容中没有有效评论行，请检查后重试。")
    if len(lines) > 5000:
        raise CleaningError("粘贴文本超过 5000 行，请改用 CSV / Excel 文件上传。")
    return pd.DataFrame(
        [{"评论ID": f"P{i:04d}", "评论内容": line} for i, line in enumerate(lines, start=1)]
    )


def guess_mapping(columns: list[str]) -> dict[str, str]:
    """根据列名猜字段映射；猜不到返回 NO_COLUMN，由用户手动选择。"""
    lowered = {str(c).strip().lower(): str(c) for c in columns}
    result: dict[str, str] = {}
    for field, aliases in _FIELD_ALIASES.items():
        found = NO_COLUMN
        for alias in aliases:
            if alias.lower() in lowered:
                found = lowered[alias.lower()]
                break
        result[field] = found
    return result


def load_demo_reviews(scenario_key: str) -> pd.DataFrame:
    """读取内置合成示例数据（列名即规范字段名）。"""
    cfg = load_scenario_config()["scenarios"][scenario_key]
    path = ROOT / cfg["demo_csv"]
    if not Path(path).exists():
        raise CleaningError(f"示例数据文件不存在：{cfg['demo_csv']}，请先运行 scripts/gen_demo_data.py。")
    return pd.read_csv(path, encoding="utf-8-sig")


def _parse_dates(series: pd.Series) -> pd.Series:
    """宽松解析日期为 YYYY-MM-DD 字符串；无法解析的置为空字符串。"""
    parsed = pd.to_datetime(series, errors="coerce", format="mixed")
    return parsed.dt.strftime("%Y-%m-%d").fillna("")


def clean_reviews(raw_df: pd.DataFrame, mapping: dict[str, str | None]) -> tuple[pd.DataFrame, dict]:
    """按字段映射清洗评论，返回（清洗后 DataFrame, 清洗报告）。

    输出列固定为：review_id, content, date, rating, likes。
    任何一步都不会抛 pandas 原始异常，统一抛 CleaningError 中文提示。
    """
    if raw_df is None or raw_df.empty:
        raise CleaningError("没有可清洗的数据，请先上传 CSV 或加载示例数据。")

    content_col = mapping.get("content")
    if not content_col or content_col == NO_COLUMN or content_col not in raw_df.columns:
        raise CleaningError("请先选择「评论内容」对应的列，这是必填字段。")

    n_raw = int(len(raw_df))
    work = pd.DataFrame(index=raw_df.index)

    # 1) 评论ID：没有就先用空字符串占位，最后统一生成
    id_col = mapping.get("review_id")
    if id_col and id_col != NO_COLUMN and id_col in raw_df.columns:
        work["review_id"] = raw_df[id_col].astype("string").fillna("").str.strip()
    else:
        work["review_id"] = ""

    # 2) 评论文本：空内容过滤
    work["content"] = raw_df[content_col].astype("string").fillna("")
    empty_mask = work["content"].str.strip() == ""
    dropped_empty = int(empty_mask.sum())
    work = work[~empty_mask].copy()

    # 3) 文本清洗 + 脱敏 + 过短过滤
    work["content"] = work["content"].map(normalize_text).map(mask_pii)
    too_short = work["content"].str.len() < 2
    dropped_too_short = int(too_short.sum())
    work = work[~too_short].copy()

    # 4) 精确去重（保留首次出现）
    dup_mask = work.duplicated(subset=["content"], keep="first")
    dropped_duplicate = int(dup_mask.sum())
    work = work[~dup_mask].copy()

    if work.empty:
        raise CleaningError("清洗后没有有效评论：请检查「评论内容」列是否选对，或数据是否为空/过短。")

    # 5) 时间字段（可选）
    date_col = mapping.get("date")
    has_date_col = bool(date_col and date_col != NO_COLUMN and date_col in raw_df.columns)
    if has_date_col:
        raw_dates = raw_df.loc[work.index, date_col]
        parsed_dates = _parse_dates(raw_dates)
        bad_dates = int((parsed_dates == "").sum())
        work["date"] = parsed_dates
    else:
        work["date"] = ""
        bad_dates = 0

    # 6) 评分（可选，1–5；越界视为缺失）
    rating_col = mapping.get("rating")
    has_rating_col = bool(rating_col and rating_col != NO_COLUMN and rating_col in raw_df.columns)
    if has_rating_col:
        rating_num = pd.to_numeric(raw_df.loc[work.index, rating_col], errors="coerce")
        bad_ratings = int(((rating_num < 1) | (rating_num > 5)).fillna(False).sum())
        work["rating"] = rating_num.where(rating_num.between(1, 5))
    else:
        work["rating"] = pd.NA
        bad_ratings = 0

    # 7) 点赞数（可选；负数按 0）
    likes_col = mapping.get("likes")
    if likes_col and likes_col != NO_COLUMN and likes_col in raw_df.columns:
        likes_num = pd.to_numeric(raw_df.loc[work.index, likes_col], errors="coerce").fillna(0)
        work["likes"] = likes_num.clip(lower=0).astype(int)
    else:
        work["likes"] = 0

    # 8) 生成/修正 review_id
    auto_ids = [f"R{i:04d}" for i in range(1, len(work) + 1)]
    ids = [
        (str(rid).strip() if str(rid).strip() else auto_ids[i])
        for i, rid in enumerate(work["review_id"].tolist())
    ]
    work["review_id"] = ids
    dup_id_mask = work["review_id"].duplicated(keep="first")
    if bool(dup_id_mask.any()):
        for pos in work.index[dup_id_mask]:
            work.at[pos, "review_id"] = f"{work.at[pos, 'review_id']}-{pos}"

    work = work.reset_index(drop=True)[["review_id", "content", "date", "rating", "likes"]]

    valid_dates = work["date"][work["date"] != ""]
    report = {
        "raw_rows": n_raw,
        "dropped_empty": dropped_empty,
        "dropped_too_short": dropped_too_short,
        "dropped_duplicate": dropped_duplicate,
        "kept": int(len(work)),
        "dropped_total": n_raw - int(len(work)),
        "has_date": bool(has_date_col and not valid_dates.empty),
        "has_rating": bool(has_rating_col and work["rating"].notna().any()),
        "bad_dates": bad_dates,
        "bad_ratings": bad_ratings,
        "date_min": str(valid_dates.min()) if not valid_dates.empty else "",
        "date_max": str(valid_dates.max()) if not valid_dates.empty else "",
        "keep_rate": round(int(len(work)) / max(n_raw, 1) * 100, 1),
    }
    return work, report


def report_steps(report: dict) -> list[dict]:
    """把清洗报告转成适合表格展示的步骤明细。"""
    rows = [{"步骤": "原始数据", "过滤条数": 0, "剩余条数": report["raw_rows"]}]
    remaining = report["raw_rows"]
    for label, key in (
        ("空内容过滤", "dropped_empty"),
        ("过短过滤（<2 字）", "dropped_too_short"),
        ("完全重复去重", "dropped_duplicate"),
    ):
        count = int(report.get(key, 0))
        remaining -= count
        rows.append({"步骤": label, "过滤条数": count, "剩余条数": remaining})
    return rows
