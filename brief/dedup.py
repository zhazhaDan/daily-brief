"""去重合并：同一事件多来源 → 一条，主来源 + 其他来源列表。

策略（不依赖 LLM，确定性可测）：
1. URL 完全相同 → 同一事件
2. 标题归一化后 Jaccard 相似度 >= 0.6 且发布时间相近（<=48h）→ 同一事件
3. 主来源 = authority 最高者；并列时取发布最早者
4. 其他来源按 authority 降序附在后面
"""
from __future__ import annotations

import re
from collections import defaultdict

_URL_STRIP = re.compile(r"^https?://|[/#?].*$")

_WORD_RE = re.compile(r"[\w\u4e00-\u9fff]+")
_FILLER = {
    "快讯", "要闻", "午报", "早报", "最新", "中文", "exclusive", "update", "breaking",
    "reuters", "报道", "消息", "快讯",
}


def norm_url(u: str) -> str:
    """URL 归一化：去协议/fragment，但保留 query 中的 id 类参数。

    （新浪7x24 的链接只靠 ?id= 区分，剥掉 query 会把几百条并成一条）
    """
    u = re.sub(r"#.*$", "", u)
    u = re.sub(r"^https?://", "", u)
    # 保留 id 类参数,丢弃跟踪参数(utm 等)
    m = re.search(r"[?&](id|aid|article_id|docid|item_id)=([^&#]+)", u, re.I)
    if m:
        base = re.sub(r"[?#].*$", "", u)
        return f"{base}?id={m.group(2)}".rstrip("/").lower()
    u = re.sub(r"\?.*$", "", u)
    return u.rstrip("/").lower()


def norm_title(t: str) -> str:
    """标题归一化 → token 集合（用于 Jaccard）。

    中文无空格：连续汉字串取 2-gram；数字/字母保留原词（小写）。
    去掉媒体套话填充词。
    """
    toks: list[str] = []
    for chunk in _WORD_RE.findall(t):
        low = chunk.lower()
        has_han = any("\u4e00" <= ch <= "\u9fff" for ch in chunk)
        if has_han:
            # 抽出该 chunk 里的汉字段做 2-gram，数字段独立成词
            parts = re.findall(r"[\u4e00-\u9fff]+|\d+|[a-zA-Z]+", chunk)
            for p in parts:
                if p.isdigit() or p.isascii() and p.isalpha():
                    toks.append(p.lower())
                else:
                    if len(p) == 1:
                        toks.append(p)
                    else:
                        toks.extend(p[i : i + 2] for i in range(len(p) - 1))
        else:
            toks.append(low)
    toks = [w for w in toks if w not in _FILLER and len(w) >= 1 and w not in "，。！？：；"]
    return " ".join(sorted(set(toks)))


def jaccard(a: str, b: str) -> float:
    sa, sb = set(a.split()), set(b.split())
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


_BIGRAM_RE = re.compile(r"[\u4e00-\u9fff]{2}")

# 强事件词需要配合「主体词」共同命中才认定同事件，避免"所有加息新闻"被并成一条
_KEY_EVENTS = ["降准", "降息", "加息", "议息", "会议纪要", "利率决议", "存款准备金",
               "LPR", "MLF", "CPI", "PPI", "PMI", "非农", "GDP", "财报"]
_SUBJECTS = ["美联储", "人民银行", "央行", "日本央行", "欧央行", "欧洲央行", "统计局",
             "财政部", "国务院", "证监会", "发改委"]


def _key_overlap(a: str, b: str) -> bool:
    """强事件词 + 主体词（同义可跨写法）双命中 → 视为同事件。"""
    ta, tb = set(a.split()), set(b.split())
    txt_a, txt_b = "".join(ta), "".join(tb)
    evt = any(k in txt_a and k in txt_b for k in _KEY_EVENTS)

    def has_subject(txt: str) -> list[str]:
        found = []
        for s in _SUBJECTS:
            if s in txt:
                found.append(s)
        # "人民银行" 含 "银行" 子串,统一归一化到主体族
        if "银行" in txt and not found:
            found.append("央行")
        if ("联储" in txt or "Fed" in txt.lower()) and "美联储" not in found:
            found.append("美联储")
        return found

    sa, sb = has_subject(txt_a), has_subject(txt_b)
    return evt and bool(set(sa) & set(sb))


def dedup(items: list[dict], title_sim: float = 0.35, hours_apart: float = 48.0) -> list[dict]:
    """合并同事件。返回新列表，每条含 primary(source/link/...) 和 others=[{source,link}]。

    中文标题 2-gram Jaccard 天然偏保守（同事件改写幅度大），
    阈值 0.35 + 时间相近双条件，误合并风险可控（还可被 LLM 摘要环节纠偏）。
    """
    groups: list[list[dict]] = []
    for it in items:
        placed = False
        for g in groups:
            rep = g[0]
            same_url = norm_url(it["link"]) == norm_url(rep["link"])
            close_time = (
                abs((it["published"] - rep["published"]).total_seconds()) <= hours_apart * 3600
            )
            na, nb = norm_title(it["title"]), norm_title(rep["title"])
            # 快讯类短标题(新浪7x24等)只按高相似度或同URL合并,禁用关键词法
            # —— 避免"市场消息:"前缀的碎讯把几百条吸进同一组
            is_short = len(it["title"]) < 25 or len(rep["title"]) < 25
            same_title = jaccard(na, nb) >= title_sim
            if not is_short:
                same_title = same_title or _key_overlap(na, nb)
            if same_url or (same_title and close_time):
                g.append(it)
                placed = True
                break
        if not placed:
            groups.append([it])

    out = []
    for g in groups:
        g_sorted = sorted(
            g,
            key=lambda x: (-x.get("authority", 0), x["published"]),
        )
        primary = dict(g_sorted[0])
        others = [
            {"source": x["source"], "link": x["link"], "published": x["published"]}
            for x in g_sorted[1:]
        ]
        primary["others"] = others
        primary["dup_count"] = len(g)
        out.append(primary)
    # 排序: 重要度降序 → 长文报道优先(碎快讯标题短) → 时间降序
    def rank(x):
        imp = x.get("importance", 0)
        text_rich = 2 if len(x.get("summary_raw", "")) > 150 else (1 if len(x["title"]) > 30 else 0)
        return (-imp, -text_rich, -x["published"].timestamp())

    out.sort(key=rank)
    return out
