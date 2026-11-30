"""RSS 抓取：feedparser + requests，单源失败只记日志不中断。

容错设计：
- 超时 / 非 200 / 解析失败 → 记 warning，返回 []
- HTML 反爬页面（36kr 等）feedparser 会解析出 0 条 → 同样返回 []，不报错
- 条目缺发布时间 → 记 warning 并丢弃（无法判断窗口，宁缺毋滥）
"""
from __future__ import annotations

import logging
import re

import feedparser
import requests

from brief.config import SourceCfg
from brief.timeutil import entry_published_sh

log = logging.getLogger("brief.fetch")

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 DailyEconBrief/1.0"
)

_TAG_RE = re.compile(r"<[^>]+>")


def clean_html(s: str | None, limit: int = 1200) -> str:
    if not s:
        return ""
    txt = _TAG_RE.sub(" ", s)
    txt = (
        txt.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )
    return re.sub(r"\s+", " ", txt).strip()[:limit]


def fetch_source(cfg: SourceCfg) -> list[dict]:
    """抓一个源，返回标准化条目列表（失败返回 []）。"""
    try:
        resp = requests.get(
            cfg.url,
            timeout=cfg.fetch_timeout,
            headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
        )
        resp.raise_for_status()
    except Exception as e:
        log.warning("源[%s]抓取失败(%s): %s", cfg.name, type(e).__name__, e)
        return []

    try:
        parsed = feedparser.parse(resp.content)
    except Exception as e:
        log.warning("源[%s]解析失败: %s", cfg.name, e)
        return []

    entries = parsed.entries[: cfg.max_items]
    if not entries:
        log.warning("源[%s]返回 0 条（可能反爬或格式异常）", cfg.name)
        return []

    out = []
    for e in entries:
        title = clean_html(getattr(e, "title", "") or "", 200)
        link = (getattr(e, "link", "") or "").strip()
        if not title or not link.startswith("http"):
            continue
        pub = entry_published_sh(e, cfg.timezone or "shanghai")
        if pub is None:
            log.info("源[%s]条目缺发布时间，丢弃: %s", cfg.name, title[:40])
            continue
        summary = clean_html(
            getattr(e, "summary", "")
            or getattr(e, "description", "")
            or "",
            400,
        )
        out.append(
            {
                "title": title,
                "link": link,
                "published": pub,  # 上海时区 aware datetime
                "summary_raw": summary,
                "source": cfg.name,
                "authority": cfg.authority,
                "hint_categories": cfg.categories,
            }
        )
    log.info("源[%s]抓到 %d 条有效条目", cfg.name, len(out))
    return out


# ---------- 深度抓取: 重点新闻拉原文正文 ----------
# 国常会/央行决议/重磅数据等,RSS 摘要不包含细节,需要原文页面正文
DEEP_DIVE_KW = [
    # 高层会议/政策
    "国常会", "国务院常务会议", "李强主持", "中央政治局", "中央经济工作",
    "财政政策", "增量政策", "一揽子", "政治局会议", "政府工作报告",
    # 货币/央行
    "央行", "人民银行", "美联储", "FOMC", "议息", "降准", "降息", "加息", "LPR",
    "MLF", "逆回购", "存款准备金", "欧央行", "日本央行", "鲍威尔",
    # 宏观数据
    "统计局", "CPI", "PPI", "PMI", "GDP", "非农", "社融", "进出口", "出口数据",
    "失业率", "消费品零售", "固定资产投资", "财政收支",
    # 部委政策
    "财政部", "发改委", "证监会", "工信部", "商务部", "住建部", "金融监管总局",
    "特别国债", "专项债", "税收政策", "房地产政策", "楼市新政", "楼市", "股市政策",
    # 重要人事/发布会
    "发布会", "吹风会", "新闻发布会",
]


def deep_fetch(url: str, timeout: int = 12) -> str:
    """抓原文页面,提取正文文本。三层策略,失败返回空。

    1) og:description / meta description —— 最稳定,任何页面都有
    2) <article>/<main> 正文(服务器偶尔直出完整页面时)
    3) JSON 数据块里的 content 字段
    """
    import re as _re

    try:
        resp = requests.get(
            url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
        )
        resp.raise_for_status()
        if resp.encoding and resp.encoding.lower() not in ("utf-8", "utf8"):
            resp.encoding = resp.apparent_encoding or "utf-8"
        html = resp.text

        # 层1: meta description(最稳定)
        m = _re.search(
            r'<meta[^>]*(?:property="og:description"|name="description")[^>]*content="([^"]{40,})"',
            html, _re.I,
        )
        if m:
            desc = m.group(1).replace("&quot;", '"').replace("&amp;", "&").strip()
            if len(desc) >= 40:
                return desc[:1500]
        # 层2: article/main 正文(服务器直出时)
        h2 = _re.sub(r"<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", html, flags=_re.S | _re.I)
        m = _re.search(r"<article[^>]*>(.+)</article>", h2, _re.S | _re.I)
        if not m:
            m = _re.search(r"<main[^>]*>(.+)</main>", h2, _re.S | _re.I)
        text = ""
        if m:
            text = _TAG_RE.sub(" ", m.group(1))
            text = _re.sub(r"\s+", " ", text).strip()
            if len(text) > 200:
                return text[:2000]

        # 层3: JSON 里的 content
        m3 = _re.search(r'"content"\s*:\s*"(.{200,}?)"', html)
        if m3:
            try:
                c = m3.group(1).encode("latin-1", "ignore").decode("unicode_escape", "ignore")
                c = _TAG_RE.sub(" ", c)
                c = _re.sub(r"\s+", " ", c).strip()
                if len(c) > 100:
                    return c[:2000]
            except Exception:
                pass
        return text if text else ""
        text = (
            text.replace("&nbsp;", " ").replace("&amp;", "&")
            .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&#39;", "'")
        )
        return _re.sub(r"\s+", " ", text).strip()[:2000]
    except Exception:
        return ""


def needs_deep_dive(title: str) -> bool:
    return any(kw in title for kw in DEEP_DIVE_KW)
