"""今日日程预告。

两个来源，互补：
1. ForexFactory 本周经济日历 JSON（公开、带精确时间）
   —— 提供海外宏观数据发布、央行讲话等硬日程
   注意该端点限流较严（429），失败只记日志，退回新闻法。
2. 新闻法：从已抓取的全量条目里找「预告类」标题
   —— 覆盖国内统计局/部委吹风会等，只保留 07:00 前已公开的预告

约束（重要）：
- 只收录「今天（上海时区）」的事件
- 事件必须有具体时间点（无时间的降级为"时间待定"仅限国内新闻法）
- ForexFactory 事件天然满足"07:00 前已公开预告"（日历提前一周发布）
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

import requests

from brief.timeutil import SHANGHAI_TZ, now_sh

log = logging.getLogger("brief.schedule")

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

# ForexFactory impact -> 中文
IMPACT_ZH = {"High": "高", "Medium": "中", "Low": "低", "Holiday": "休市", "Non-Economic": "非经济"}

# 主要国家/货币映射（仅保留对国内读者重要的）
COUNTRY_ZH = {
    "USD": "美国", "CNY": "中国", "EUR": "欧元区", "JPY": "日本",
    "GBP": "英国", "AUD": "澳大利亚", "CAD": "加拿大", "NZD": "新西兰",
    "CHF": "瑞士", "ALL": "全球",
}

# 新闻法预告词
_SCHEDULE_KW = [
    "将发布", "将公布", "将举行", "将召开", "预告", "日程", "定于", "拟于",
    "今日", "议息", "吹风会", "发布会", "新闻发布会",
    "to unveil", "to release", "to hold", "will release", "will hold",
]

_TIME_PATTERNS = [
    (re.compile(r"(\d{1,2})月(\d{1,2})日(\d{1,2})[时:：](\d{2})"), "mdhm"),
    (re.compile(r"(\d{1,2})月(\d{1,2})日\s*(\d{1,2})[时点]"), "mdh"),
    (re.compile(r"今日(\d{1,2})[时:：](\d{2})"), "hm"),
    (re.compile(r"(?:^|\s)(\d{1,2})[时:：](\d{2})分?(?:\s|$)"), "hm"),
    (re.compile(r"at\s+(\d{1,2}):(\d{2})\s*(?:a\.m\.|AM)"), "hm"),
    (re.compile(r"at\s+(\d{1,2}):(\d{2})\s*(?:p\.m\.|PM)"), "hm_pm"),
]


def fetch_ff_calendar(today) -> list[dict]:
    """拉 ForexFactory 本周日历，返回今天(上海时区)的事件。失败返回 []。"""
    try:
        r = requests.get(
            FF_URL,
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
        )
        if r.status_code == 429:
            log.warning("ForexFactory 日历被限流(429)，跳过该来源")
            return []
        r.raise_for_status()
        items = r.json()
    except Exception as e:
        log.warning("ForexFactory 日历获取失败: %s", e)
        return []

    out = []
    for it in items:
        try:
            t = datetime.fromisoformat(it["date"]).astimezone(SHANGHAI_TZ)
        except (KeyError, ValueError):
            continue
        if t.date() != today:
            continue
        impact = IMPACT_ZH.get(it.get("impact", ""), it.get("impact", ""))
        country = COUNTRY_ZH.get(it.get("country", ""), it.get("country", ""))
        title = f"{country}{it.get('title', '')}"
        # 次要事件折叠：仅保留高/中影响或主要经济体的
        if impact == "低" and it.get("country") not in ("USD", "CNY", "EUR", "JPY"):
            continue
        # 链接: ForexFactory 详情页（同一日历的公开页面）
        out.append(
            {
                "title": title,
                "time": t,
                "source": "ForexFactory经济日历",
                "link": "https://www.forexfactory.com/calendar",
                "impact": impact,
                "detail": f"重要度:{impact}",
            }
        )
    out.sort(key=lambda x: x["time"])
    log.info("ForexFactory 日历: 今日 %d 个事件", len(out))
    return out


# ---------- 新闻法 ----------

def _extract_event_time(text: str, today) -> datetime | None:
    for pat, kind in _TIME_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        g = [int(x) if x else 0 for x in m.groups()]
        try:
            if kind == "mdhm":
                mo, d, h, mi = g
                return datetime(today.year, mo, d, h, mi, tzinfo=SHANGHAI_TZ)
            if kind == "mdh":
                mo, d, h = g
                return datetime(today.year, mo, d, h, 0, tzinfo=SHANGHAI_TZ)
            if kind == "hm":
                h, mi = g
                return datetime(today.year, today.month, today.day, h, mi, tzinfo=SHANGHAI_TZ)
            if kind == "hm_pm":
                h, mi = g
                h = h + 12 if h < 12 else h
                return datetime(today.year, today.month, today.day, h, mi, tzinfo=SHANGHAI_TZ)
        except ValueError:
            continue
    return None


def is_announcement(title: str) -> bool:
    return any(kw in title for kw in _SCHEDULE_KW)


def build_schedule_from_news(items: list[dict], today, cutoff) -> list[dict]:
    """从全量已抓条目里筛「预告类」。预告本身必须在 cutoff(今天07:00) 前发布。"""
    out = []
    seen = set()
    for it in items:
        if it["published"] >= cutoff:
            continue
        title = it["title"]
        if not is_announcement(title):
            continue
        ev_time = _extract_event_time(title + " " + it.get("summary_raw", ""), today)
        if ev_time is not None and ev_time.date() != today:
            continue
        if ev_time is None and not _mentions_today(title, today):
            continue
        key = title[:24]
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "title": title,
                "time": ev_time,
                "source": it["source"],
                "link": it["link"],
                "impact": "",
                "detail": "来自新闻预告",
            }
        )
    out.sort(key=lambda x: (x["time"] is None, x["time"] or datetime.max.replace(tzinfo=SHANGHAI_TZ)))
    return out[:10]


def _mentions_today(title: str, today) -> bool:
    kw = ["今日", "今天", f"{today.month}月{today.day}日", "本交易日", f"{today.day}日"]
    return any(k in title for k in kw)


def build_schedule(news_items: list[dict], today) -> list[dict]:
    """主入口：ForexFactory 日历 + 新闻法，合并去重（同标题前缀）。"""
    cutoff = datetime(today.year, today.month, today.day, 7, 0, tzinfo=SHANGHAI_TZ)
    ff = fetch_ff_calendar(today)
    from_news = build_schedule_from_news(news_items, today, cutoff)

    # 合并：按时间排序，ForexFactory 优先（时间精确）
    merged = ff + from_news
    merged.sort(key=lambda x: (x["time"] is None, x["time"] or datetime.max.replace(tzinfo=SHANGHAI_TZ)))
    return merged[:15]
