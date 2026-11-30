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


def clean_html(s: str | None, limit: int = 400) -> str:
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
