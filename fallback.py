"""无 API Key / LLM 不可用时的规则降级引擎。

- 完全离线、确定性；输出结构与 LLM 抽取结果一致（review_id / overall_sentiment /
  confidence / aspects / summary），便于管线与看板无差别消费。
- 规则模式置信度上限 0.5，页面会明确标注「规则降级模式，非大模型结果」。
- 情感判定：有评分时以评分为主（4–5 正向 / 3 中性 / 1–2 负向）；无评分时用情感词典。
- 方面判定：每场景每标签一组关键词；命中即抽取包含关键词的原文子句作为 evidence。
"""

from __future__ import annotations

import re
from typing import Any

from schema import MAX_ASPECTS, MAX_SUMMARY_CHARS, normalize_review_result

RULE_CONFIDENCE_OVERALL = 0.5
RULE_CONFIDENCE_ASPECT = 0.45

# ---------------------------------------------------------------------------
# 情感词典（正向 / 负向；含常见网络口语）
# ---------------------------------------------------------------------------
POS_WORDS: tuple[str, ...] = (
    "很好", "不错", "喜欢", "满意", "推荐", "超出预期", "惊艳", "流畅", "扎实", "划算",
    "值得", "给力", "舒服", "方便", "及时", "清晰", "稳定", "贴心", "好看", "精彩",
    "过瘾", "感动", "在线", "厉害", "放心", "耐用", "好评", "香", "爽", "燃", "上头",
    "紧凑", "漂亮", "精致", "考究", "还原", "贴脸", "真诚", "温暖", "出彩", "实用",
    "好吃", "好喝", "新鲜", "满意", "快", "清楚", "干净", "利落", "舒服", "耐看",
    "高级", "用心", "有质感", "值回", "不贵", "便宜", "超值", "省心", "友好", "克制",
    "勤快", "顺滑", "顺手", "认真", "解决", "退了", "很快", "很好",
)

NEG_WORDS: tuple[str, ...] = (
    "太差", "很差", "差劲", "失望", "垃圾", "骗", "坑", "太慢", "拖沓", "拖", "烂",
    "尴尬", "面瘫", "五毛", "劣质", "廉价", "推诿", "闪退", "卡顿", "卡得",
    "烦", "恶心", "离谱", "不值", "智商税", "套路", "装死", "摆设", "反人类", "标题党",
    "漏洞", "脚趾", "难受", "无聊", "难用", "臃肿", "吃相", "气死", "掉色", "线头",
    "色差", "不准", "磕坏", "稀烂", "没人理", "收不到", "用不了", "懒得", "偏小",
    "偏大", "太贵", "简陋", "压得", "碎了", "坏了", "敷衍", "出戏",
    "仓促", "拖沓", "差点睡着", "没记忆点", "一般", "中规中矩", "及格", "凑单",
    "色差", "缩水", "涨价", "弹窗", "小红点", "收不到", "不搭", "没质感", "吵",
    "不吓人", "不可", "没更新", "半年没更新", "排了四十分钟", "五天", "三天",
)

NEGATION_PREFIXES: tuple[str, ...] = ("不", "没", "无", "别", "未", "非", "没有", "毫无", "并不", "不太", "不够")

STRONG_NEG_WORDS: tuple[str, ...] = (
    "太差", "垃圾", "骗", "烂尾", "面瘫", "五毛", "恶心", "反人类", "烂", "气死",
    "智商税", "推诿", "装死", "要命", "离谱", "劣质", "吃相", "闪退", "用不了",
)

# ---------------------------------------------------------------------------
# 各场景「标签 -> 关键词」映射（标签名必须与 config/taxonomy.json 一致）
# ---------------------------------------------------------------------------
SCENARIO_KEYWORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "movie": {
        "故事逻辑": ("逻辑", "剧情", "情节", "伏笔", "故事", "剧本", "编剧", "讲得很", "讲清楚"),
        "节奏": ("节奏", "剪辑", "拖沓", "拖", "紧凑", "废戏", "转场", "慢"),
        "结局": ("结局", "结尾", "收尾", "烂尾"),
        "改编还原": ("原著", "改编", "还原", "魔改", "书粉"),
        "演员演技": ("演技", "表演", "演得", "面瘫", "哭戏", "配角", "台词像"),
        "角色选角": ("选角", "角色", "贴脸", "人设", "不搭", "出戏"),
        "画面特效": ("画面", "特效", "质感", "摄影", "镜头", "五毛", "大场面", "壁纸"),
        "配乐音效": ("配乐", "音效", "音乐", "视听", "声音", "BGM"),
        "服化道美术": ("服化道", "服装", "造型", "化妆", "美术", "道具"),
        "台词": ("台词", "对白", "旁白", "念课文"),
        "情绪共鸣": ("共鸣", "共情", "看哭", "感动", "后劲", "抹眼泪", "暖暖", "打动"),
        "观影爽感": ("爽", "过瘾", "燃", "精彩", "带劲", "上头", "好看", "动作戏"),
        "氛围紧张": ("紧张", "氛围", "气氛", "悬疑", "吓人", "压迫感", "攥着扶手"),
        "营销预期": ("宣传", "营销", "预告", "预期", "吹", "被骗", "骗进", "没抱期待"),
        "票价排片": ("票价", "排片", "影院", "场次", "满座", "值回", "三十块"),
    },
    "ecommerce": {
        "质量做工": ("质量", "做工", "材质", "面料", "厚实", "接缝", "线头", "掉色", "耐用", "扎实", "品质"),
        "外观颜值": ("外观", "颜值", "颜色", "好看", "设计", "款式", "色差", "实物"),
        "尺寸规格": ("尺码", "尺寸", "大小", "偏小", "偏大", "容量", "规格", "合身", "小一圈"),
        "功能性能": ("功能", "操作", "简单", "说明书", "基础", "性能"),
        "使用效果": ("效果", "用了", "回购", "有用", "没用", "智商税"),
        "发货速度": ("发货", "出库", "催", "几天", "物流慢", "还没发货"),
        "配送服务": ("快递", "配送", "小哥", "送货", "驿站", "上门", "次日"),
        "包装破损": ("压得", "磕坏", "磕碰", "稀烂", "破损", "磕坏"),
        "价格性价比": ("价格", "性价比", "值", "不值", "便宜", "贵", "划算", "同款"),
        "优惠活动": ("优惠", "活动", "券", "赠品", "小样", "活动价", "凑单"),
        "客服售后": ("客服", "售后", "回复", "解决", "机器人", "转人工"),
        "退换货": ("退货", "退款", "退换", "换货", "上门取件"),
        "商家态度": ("商家", "态度", "推诿", "装死", "实在", "补发"),
        "商品包装": ("包装", "盒子", "礼盒", "送人", "简陋"),
    },
    "app": {
        "功能缺失": ("功能", "没有", "找不到", "缺", "搜索"),
        "操作交互": ("操作", "顺手", "手势", "入口", "逻辑", "反人类", "难用", "注销"),
        "稳定性闪退": ("闪退", "崩溃", "稳定", "打不开"),
        "性能卡顿": ("卡", "卡顿", "加载", "流畅", "转圈", "快", "慢", "弱网", "流量"),
        "内容质量": ("内容", "干货", "标题党", "空洞", "质量", "参差不齐"),
        "内容更新": ("内容更新", "更新很", "新内容", "热点", "半年没更新"),
        "广告体验": ("广告", "开屏", "弹窗", "摇一摇"),
        "登录注册": ("登录", "注册", "验证码", "手机号", "注销"),
        "会员付费": ("会员", "价格", "权益", "月卡", "续费"),
        "扣费退款": ("扣费", "扣了", "退款", "误扣"),
        "客服反馈": ("客服", "反馈", "没人理", "修复", "bug"),
        "隐私权限": ("权限", "隐私", "通讯录", "人脸", "绑手机号"),
        "界面设计": ("界面", "字体", "配色", "设计", "清爽", "乱", "小红点"),
        "版本更新": ("版本", "更新", "新版", "旧版", "改回"),
    },
}

_CLAUSE_RE = re.compile(r"[^，。！？；,.!?;：:\n]+")


# 本身不是否定用法的常见词，避免「不过很好」被误翻转
_NON_NEGATION_TAILS = ("不过", "不仅", "不只", "不止", "不光", "不愧", "不管", "不论", "不错", "不少", "不断")


def _is_negated(text: str, idx: int) -> bool:
    """判断 idx 处的词是否被否定：直接前缀否定词，或「没有…」「不…」后隔 ≤2 个字符。"""
    prefix = text[max(0, idx - 4) : idx]
    if not prefix:
        return False
    if any(prefix.endswith(tail) for tail in _NON_NEGATION_TAILS):
        return False
    if any(prefix.endswith(head) for head in NEGATION_PREFIXES):
        return True
    return bool(re.search(r"(没有|没|无|不|未|别|非)[^，。！？；,.!?;\s]{0,2}$", prefix))


def _score_text(text: str) -> int:
    """词典评分：正向词 +1、负向词 -1；被否定的词极性反转。"""
    score = 0
    for w in POS_WORDS:
        start = 0
        while True:
            i = text.find(w, start)
            if i == -1:
                break
            score += -1 if _is_negated(text, i) else 1
            start = i + len(w)
    for w in NEG_WORDS:
        start = 0
        while True:
            i = text.find(w, start)
            if i == -1:
                break
            score += 1 if _is_negated(text, i) else -1
            start = i + len(w)
    return score


def _clauses(content: str) -> list[str]:
    return [m.group(0).strip() for m in _CLAUSE_RE.finditer(content) if m.group(0).strip()]


def _safe_evidence(content: str, keyword: str) -> str:
    """取包含关键词的原文子句；保证返回值是 content 的连续子串。"""
    for clause in _clauses(content):
        if keyword in clause and clause in content:
            return clause[:60]
    idx = content.find(keyword)
    if idx == -1:
        return ""
    start = max(0, idx - 10)
    frag = content[start : idx + len(keyword) + 14]
    return frag if frag in content else keyword


def _overall_sentiment(content: str, rating: Any) -> str:
    """有评分用评分；无评分用词典。"""
    if rating is not None:
        try:
            r = float(rating)
        except (TypeError, ValueError):
            r = None
        if r is not None and r == r:
            if r >= 4:
                return "positive"
            if r <= 2:
                return "negative"
            return "neutral"
    score = _score_text(content)
    if score > 0:
        return "positive"
    if score < 0:
        return "negative"
    return "neutral"


def _match_aspects(scenario_key: str, content: str, overall: str) -> list[dict]:
    keyword_map = SCENARIO_KEYWORDS.get(scenario_key, {})
    scored: list[tuple[int, int, str, tuple[str, ...]]] = []
    for order, (tag, keywords) in enumerate(keyword_map.items()):
        hits = [k for k in keywords if k in content]
        if hits:
            scored.append((len(hits), -order, tag, tuple(hits)))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)

    aspects: list[dict] = []
    for _, _, tag, hits in scored[:MAX_ASPECTS]:
        keyword = hits[0]
        evidence = _safe_evidence(content, keyword)
        # 方面级情感：优先看包含关键词的句子；句子无倾向时用整体情感
        clause_score = _score_text(evidence) if evidence else 0
        if clause_score > 0:
            sentiment = "positive"
        elif clause_score < 0:
            sentiment = "negative"
        else:
            sentiment = overall
        if sentiment == "negative":
            urgency = "high" if any(w in content for w in STRONG_NEG_WORDS) else "medium"
        else:
            urgency = "low"
        aspects.append(
            {
                "aspect": tag,
                "sentiment": sentiment,
                "evidence": evidence,
                "confidence": RULE_CONFIDENCE_ASPECT,
                "urgency": urgency,
            }
        )
    return aspects


def analyze_review_rule(
    review_id: str,
    content: str,
    rating: Any = None,
    scenario_key: str = "movie",
) -> dict:
    """对单条评论做规则抽取，返回与 LLM 结果同构的 dict（已通过 schema 规整）。"""
    overall = _overall_sentiment(content, rating)
    aspects = _match_aspects(scenario_key, content, overall)
    first_clause = _clauses(content)[0] if _clauses(content) else content
    raw = {
        "review_id": str(review_id),
        "overall_sentiment": overall,
        "confidence": RULE_CONFIDENCE_OVERALL,
        "aspects": aspects,
        "summary": first_clause[:MAX_SUMMARY_CHARS],
    }
    try:
        normalized, _issues = normalize_review_result(
            raw,
            review_id=str(review_id),
            content=content,
            allowed_tags=list(SCENARIO_KEYWORDS.get(scenario_key, {})),
        )
        return normalized
    except Exception:
        # 理论上不会走到这里；兜底返回最小结构，绝不让单条评论拖垮整批
        return {
            "review_id": str(review_id),
            "overall_sentiment": overall,
            "confidence": RULE_CONFIDENCE_OVERALL,
            "aspects": [],
            "summary": content[:MAX_SUMMARY_CHARS],
        }
