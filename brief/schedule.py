"""今日日程预告 —— 仅国内。

数据来源：从中国新闻源（新浪7x24/华尔街见闻/东财）里提取「预告类」标题
  —— 覆盖统计局数据发布、部委发布会/吹风会、重要论坛等
  —— 只保留 08:30 前已公开的预告
  —— 排除海外事件（美联储/欧央行等属国际新闻，不进国内日程）

约束（重要）：
- 只收录「今天（上海时区）」的国内事件
- 事件有具体时间点的标注时间，无时间的标「时间待定」
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from brief.timeutil import SHANGHAI_TZ

log = logging.getLogger("brief.schedule")

# 预告类标题特征
_SCHEDULE_KW = [
    "将发布", "将公布", "将举行", "将召开", "预告", "日程", "定于", "拟于",
    "今日", "吹风会", "发布会", "新闻发布会", "将开幕",
]

# 海外事件关键词（日程预告只做国内）。注意只用「海外主体词」，
# 不用 CPI/PMI 这类指标缩写——那会误伤"中国11月CPI将公布"
_FOREIGN_KW = [
    "美联储", "FOMC", "欧央行", "欧洲央行", "日本央行", "日本", "美国", "欧洲",
    "欧元区", "英国", "英国央行", "澳洲联储", "澳大利亚", "加拿大央行", "非农",
    "韩国", "印度", "俄罗斯", "巴西", "ForexFactory",
    "Fed", "ECB", "BOJ", "BOE", "RBA", "BOC",
    "拉加德", "鲍威尔", "植田和男", "贝利",
]


def is_domestic(title: str) -> bool:
    """判断是否国内事件（日程预告只收录国内）。"""
    return not any(kw in title for kw in _FOREIGN_KW)


_TIME_PATTERNS = [
    (re.compile(r"(\d{1,2})月(\d{1,2})日(\d{1,2})[时:：](\d{2})"), "mdhm"),
    (re.compile(r"(\d{1,2})月(\d{1,2})日\s*(\d{1,2})[时点]"), "mdh"),
    (re.compile(r"今日(\d{1,2})[时:：](\d{2})"), "hm"),
    (re.compile(r"(?:^|\s)(\d{1,2})[时:：](\d{2})分?(?:\s|$)"), "hm"),
]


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
        except ValueError:
            continue
    return None


def is_announcement(title: str) -> bool:
    return any(kw in title for kw in _SCHEDULE_KW)


# 日程预告的经济相关性词(统计局数据/央行/部委会议/论坛/发布会)
_ECON_SCHEDULE_KW = [
    "统计局", "数据", "PMI", "CPI", "PPI", "GDP", "社融", "进出口", "出口", "进口",
    "央行", "人民银行", "财政部", "发改委", "证监会", "商务部", "工信部", "住建部",
    "金融监管总局", "国务院", "国常会", "发布会", "吹风会", "新闻发布", "例行",
    "论坛", "峰会", "会议", "LPR", "逆回购", "MLF", "国债", "专项债", "拍卖",
    "业绩", "财报", "听证", "表决", "开市", "休市", "解禁", "新股",
]


def _is_econ_schedule(title: str) -> bool:
    """日程预告只要经济/财经相关事件(排除社会新闻/航天/体育等)。"""
    return any(kw in title for kw in _ECON_SCHEDULE_KW)


def build_schedule_from_news(items: list[dict], today, cutoff) -> list[dict]:
    """从全量已抓条目里筛「国内预告类」。预告本身必须在 cutoff（今天 08:30）前发布。"""
    out = []
    seen = set()
    for it in items:
        if it["published"] >= cutoff:
            continue
        title = it["title"]
        if not is_announcement(title):
            continue
        if not is_domestic(title):
            continue
        if not _is_econ_schedule(title):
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
    """主入口：从中国新闻源提取国内预告（08:30 前已公开）。"""
    cutoff = datetime(today.year, today.month, today.day, 8, 30, tzinfo=SHANGHAI_TZ)
    from_news = build_schedule_from_news(news_items, today, cutoff)
    from_news.sort(key=lambda x: (x["time"] is None, x["time"] or datetime.max.replace(tzinfo=SHANGHAI_TZ)))
    return from_news[:15]
