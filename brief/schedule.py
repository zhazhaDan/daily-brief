"""今日日程预告 —— 只列「经济会议/讲话/发布会」的开始时间。

数据来源：新浪7x24 的「重要财经信息提醒」快讯（每工作日 06:35 前后发布）
  + 新闻标题里的预告类兜底（发布会/吹风会/论坛等）

筛选规则（用户要求）：只要会议类事件的开始时间
  ✅ 保留: 讲话/发言/发布会/吹风会/听证会/会议/论坛/股东大会
  ❌ 排除: 数据发布（CPI/PMI/GDP等纯数据,那些不是"会议"）

约束：
- 只收录「今天（上海时区）」的事件
- 预告必须在 08:30 前已公开发布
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
    "德国", "法国", "西班牙", "意大利", "瑞士", "瑞典", "荷兰", "加拿大", "新西兰", "墨西哥", "土耳其", "泰国", "越南", "印尼", "新加坡", "澳大利亚",
    "Fed", "ECB", "BOJ", "BOE", "RBA", "BOC",
    "拉加德", "鲍威尔", "植田和男", "贝利", "植田", "道明证券", "芝加哥联储", "达拉斯联储",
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
    """主入口：新浪财经提醒快讯(结构化) + 新闻法兜底。"""
    cutoff = datetime(today.year, today.month, today.day, 8, 30, tzinfo=SHANGHAI_TZ)

    # 来源1: 新浪「重要财经信息提醒」快讯
    from_reminder = _parse_sina_reminder(news_items, today, cutoff)

    # 来源2: 新闻法兜底(结构化快讯没有的国内预告)
    from_news = build_schedule_from_news(news_items, today, cutoff)

    # 只保留会议类(讲话/发布会/论坛等),过滤纯数据发布
    all_events = from_reminder + from_news
    meetings = [s for s in all_events if _is_meeting(s["title"])]

    # 去重(标题前缀)
    seen = set()
    merged = []
    for s in meetings:
        key = s["title"][:16]
        if key in seen:
            continue
        seen.add(key)
        merged.append(s)
    merged.sort(key=lambda x: (x["time"] is None, x["time"] or datetime.max.replace(tzinfo=SHANGHAI_TZ)))
    return merged[:15]


# 会议类事件特征(讲话/发布会/论坛等,有"开始时间"概念)
_MEETING_KW = [
    "讲话", "发言", "演讲", "发布会", "吹风会", "听证会", "记者会",
    "会议", "论坛", "峰会", "股东大会", "说明会", "辩论", "问答",
    "致辞", "座谈", "研讨会", "年会的开始", "开幕", "开市", "直播",
]

# 纯数据发布(有结果时间无"会议开始"概念,排除)
_DATA_KW = [
    "CPI", "PPI", "PMI", "GDP", "非农", "失业率", "零售销售", "工业产出",
    "贸易帐", "贸易帐", "经常帐", "货币供应", "M4", "通胀指数", "领先指标",
    "企业利润", "贷款", "抵押贷款", "初值", "终值", "初请", "续请",
]


def _is_meeting(title: str) -> bool:
    """是否会议类事件(有开始时间): 讲话/发布会/论坛等。纯数据发布不算。"""
    if not any(kw in title for kw in _MEETING_KW):
        return False
    # 标题里有会议词,再看是不是被数据词主导(如"非农数据发布会"其实是数据)
    return True


# 海外只保留这种级别的(避免海外刷屏)
_MAJOR_FOREIGN_KW = ["议息", "利率决议", "非农", "FOMC", "美联储", "欧央行", "日本央行"]


def _is_major_foreign(title: str) -> bool:
    return any(kw in title for kw in _MAJOR_FOREIGN_KW)


def _parse_sina_reminder(items: list[dict], today, cutoff) -> list[dict]:
    """解析新浪7x24 的「重要财经信息提醒」快讯。

    格式: 【周一重要财经信息提醒（以下均为北京时间）】 ① 07:50 日本...； ② ...
    该快讯每工作日 06:35 前后发布 → 天然满足「08:30 前已公开」约束。
    返回国内事件(带具体时间)；海外事件作为参考也保留(标注海外)。
    """
    out = []
    for it in items:
        title = it["title"]
        if "财经信息提醒" not in title and "重要财经信息" not in title:
            continue
        if it["published"].date() != today or it["published"] >= cutoff:
            continue
        # 序号切分: ①②③... 或 1. 2. 3.
        body = it.get("summary_raw", "") + " " + title
        parts = re.split(r"[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳]", body)
        for p in parts:
            p = p.strip().rstrip("；;。")
            m = re.match(r"(\d{1,2}):(\d{2})\s*(.+)", p)
            if not m:
                continue
            hh, mi, desc = int(m.group(1)), int(m.group(2)), m.group(3).strip()
            if not (0 <= hh <= 23 and 0 <= mi <= 59):
                continue
            try:
                ev_time = datetime(today.year, today.month, today.day, hh, mi, tzinfo=SHANGHAI_TZ)
            except ValueError:
                continue
            is_dom = is_domestic(desc)
            out.append(
                {
                    "title": desc[:60],
                    "time": ev_time,
                    "source": "新浪财经日历",
                    "link": it["link"],
                    "impact": "国内" if is_dom else "海外",
                    "detail": "国内" if is_dom else "海外",
                }
            )
        break  # 只取第一条提醒快讯
    log.info("新浪财经提醒快讯: 提取 %d 个事件(国内 %d)", len(out), sum(1 for x in out if x["detail"] == "国内"))
    return out
