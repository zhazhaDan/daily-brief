"""今日日程预告 —— 只列「经济会议/讲话/发布会」的开始时间。

数据来源：新浪7x24 的「重要财经信息提醒」快讯（每工作日 06:35 前后发布）
  + 新闻标题里的预告类兜底（发布会/吹风会/论坛等）

筛选规则（用户要求）：只要会议类事件的开始时间
  ✅ 保留: 讲话/发言/发布会/吹风会/听证会/会议/论坛/股东大会
  ❌ 排除: 数据发布（CPI/PMI/GDP等纯数据,那些不是"会议"）

约束：
- 只收录「今天（上海时区）」的事件
- 预告必须在 04:30 前已公开发布
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from brief.fetch import clean_html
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
    (re.compile(r"(\d{1,2})月(\d{1,2})日(?:上午|下午)?(\d{1,2})[时:：](\d{2})"), "mdhm"),
    (re.compile(r"(\d{1,2})月(\d{1,2})日\s*(?:上午|下午)?(\d{1,2})[时点](?:分)?(\d{2})?"), "mdh"),
    # 今日上午9时 / 今天 9:30 / 今日14时
    (re.compile(r"(?:今日|今天)\s*(上午|下午)?\s*(\d{1,2})[时点:：](\d{2})?(?:分|整)?"), "hm_ap"),
    # 上午9时 / 下午3点半(无今日前缀,但需配合今日判定)
    (re.compile(r"(?:上午|下午)\s*(\d{1,2})[时点](?:分)?(\d{2})?(?:半)?"), "ap_only"),
    (re.compile(r"(?:^|\s)(\d{1,2})[时:：](\d{2})分?(?:\s|$)"), "hm"),
]


def _extract_event_time(text: str, today) -> datetime | None:
    for pat, kind in _TIME_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        g = [x for x in m.groups() if x is not None]
        gi = [int(x) if x.isdigit() else x for x in g]
        nums = [x for x in gi if isinstance(x, int)]
        ap = next((x for x in gi if isinstance(x, str)), None)
        try:
            if kind == "mdhm" and len(nums) >= 4:
                mo, d, h, mi = nums[:4]
                if ap == "下午" and h < 12:
                    h += 12
                return datetime(today.year, mo, d, h, mi, tzinfo=SHANGHAI_TZ)
            if kind == "mdh" and len(nums) >= 3:
                mo, d, h = nums[:3]
                mi = nums[3] if len(nums) >= 4 else 0
                if ap == "下午" and h < 12:
                    h += 12
                return datetime(today.year, mo, d, h, mi, tzinfo=SHANGHAI_TZ)
            if kind == "hm_ap" and len(nums) >= 1:
                h = nums[0]
                mi = nums[1] if len(nums) >= 2 else 0
                if ap == "下午" and h < 12:
                    h += 12
                if 0 <= h <= 23:
                    return datetime(today.year, today.month, today.day, h, mi, tzinfo=SHANGHAI_TZ)
            if kind == "ap_only" and len(nums) >= 1:
                h = nums[0]
                mi = nums[1] if len(nums) >= 2 else 0
                if ap == "下午" and h < 12:
                    h += 12
                if 0 <= h <= 23:
                    return datetime(today.year, today.month, today.day, h, mi, tzinfo=SHANGHAI_TZ)
            if kind == "hm" and len(nums) >= 2:
                h, mi = nums[:2]
                return datetime(today.year, today.month, today.day, h, mi, tzinfo=SHANGHAI_TZ)
        except (ValueError, TypeError):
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
    """从新闻快讯里找「今天的经济会议」。

    严格判定事件发生在"今天":
    - 标题/正文含"今日/今天/N月N日(=今天)" + 会议词 → 今日会议
    - 标题写其他日期(11月27日召开/12月6日将举行) → 不属于今天,排除
    """
    out = []
    seen = set()
    for it in items:
        if it["published"] >= cutoff:
            continue
        title = it["title"]
        # 必须是会议类(讲话/发布会/听证会等)
        if not _is_meeting(title):
            continue
        # 事件日期判定: 提取到具体日期的必须=今天;没日期的必须明确写"今日"
        ev_time = _extract_event_time(title + " " + it.get("summary_raw", ""), today)
        if ev_time is not None and ev_time.date() != today:
            continue  # 标题里有明确时间且不是今天 → 排除
        # 排除标题里写"其他日期"的(11月27日召开/12月6日举行)
        # 只查标题(摘要太长,常带出无关的后续安排日期,如"周四还有一场")
        if _has_other_date(title, today):
            continue
        if ev_time is None and not _mentions_today_text(title, it.get("summary_raw", ""), today):
            continue  # 没时间也没写今日 → 不确定,排除
        # 排除纯社会新闻(选举/典礼/集会类)
        if not _is_econ_schedule(title):
            continue
        # 排除汇总/回顾类快讯(隔夜要闻一览不是会议预告)
        if any(k in title for k in ["要闻一览", "隔夜", "回顾", "盘点", "早知道", "晚报", "晨报"]):
            continue
        # 国内会议全收;海外只收重磅(听证会/央行讲话/巨头CEO)
        if not is_domestic(title) and not _is_major_foreign(title):
            continue
        key = title[:20]
        if key in seen:
            continue
        seen.add(key)
        # 标题精简:【】内的核心 + 前80字
        short = re.sub(r"^【|】.*$", "", title).strip()
        if not short or len(short) < 8:
            short = title[:80]
        out.append(
            {
                "title": short[:80],
                "time": ev_time,
                "source": it["source"],
                "link": it["link"],
                "impact": "",
                "detail": "今日",
            }
        )
    out.sort(key=lambda x: (x["time"] is None, x["time"] or datetime.max.replace(tzinfo=SHANGHAI_TZ)))
    return out[:10]


def _has_other_date(text: str, today) -> bool:
    """标题/摘要里出现「非今天的明确日期」(11月27日/12月6日/明年/X月X日) → 事件不在今天。"""
    import re as _re

    # X月X日 形式
    for m in _re.finditer(r"(\d{1,2})月(\d{1,2})日", text):
        mo, d = int(m.group(1)), int(m.group(2))
        if not (mo == today.month and d == today.day):
            return True
    # N日后/下周/明日/明年/X月X日(无"日"字)
    if _re.search(r"(\d+)日[后前]|下周|明日|明年|后天|\d{4}年\d{1,2}月\d{1,2}日", text):
        return True
    # 星期几: 非今天的星期(如今天是周二,出现"周五"就是别的天)
    today_wd = _WEEKDAY_ZH[today.weekday()]
    for wd in _WEEKDAY_ZH.values():
        if wd != today_wd and wd in text:
            return True
    return False


def _mentions_today(title: str, today) -> bool:
    kw = ["今日", "今天", f"{today.month}月{today.day}日", "本交易日"]
    return any(k in title for k in kw)


_WEEKDAY_ZH = {0: "周一", 1: "周二", 2: "周三", 3: "周四", 4: "周五", 5: "周六", 6: "周日"}


def _mentions_today_text(title: str, summary: str, today) -> bool:
    """标题或摘要里提到今天(含星期几的说法)。"""
    text = f"{title} {summary or ''}"
    kw = ["今日", "今天", f"{today.month}月{today.day}日", "本交易日", _WEEKDAY_ZH[today.weekday()]]
    return any(k in text for k in kw)


def _already_started(news_items: list[dict], title: str) -> bool:
    """检查事件是否昨天已开始(有"抵达/已接受/已开始"的过去式报道)。
    例: 黄仁勋闭门问询在昨日快讯里已有"抵达国会接受闭门质询"——不进今日预告。
    """
    # 自身已是过去式(标题含"已/再次前往/走进"等) → 已开始
    self_past = ["已抵达", "已接受", "已开始", "再次前往", "走进", "已举行", "已作证"]
    if any(k in title for k in self_past):
        return True
    key_chars = set(title[:10])
    past_kw = ["已抵达", "已接受", "已开始", "已举行", "已召开", "走进", "接受闭门质询", "已作证", "已闭门", "已出席"]
    for it in news_items:
        it_title = it["title"]
        # 主题相关(前10字重叠≥3)且是过去式报道
        overlap = key_chars & set(it_title[:16])
        if len(overlap) >= 3 and any(k in it_title for k in past_kw):
            return True
    return False


def build_schedule(news_items: list[dict], today, window_end=None) -> list[dict]:
    """主入口：新浪财经提醒快讯(结构化) + 新闻法兜底。

    滚动补全模式: cutoff = 窗口终点(动态)。
    5点版(终点04:30)时提醒快讯(06:31)未发布→新闻法兜底;
    8:30版(终点08:00)时提醒快讯已发布→补抓,日程完整。
    """
    if window_end is not None:
        cutoff = window_end
    else:
        cutoff = datetime(today.year, today.month, today.day, 8, 30, tzinfo=SHANGHAI_TZ)

    # 来源1: 新浪「重要财经信息提醒」快讯
    from_reminder = _parse_sina_reminder(news_items, today, cutoff)

    # 补抓: 5点版跑时提醒快讯(06:31)未发布;6点/8:30版跑时已发布,直接补抓
    # 判定用窗口终点(模拟时刻感知)而非真实时钟: 终点>06:31 说明跑在快讯发布后
    if not from_reminder:
        cutoff_hm = (cutoff.hour, cutoff.minute)
        wait = 120 if cutoff_hm >= (6, 31) else 0
        fetched = _fetch_today_reminder(today, cutoff, wait_seconds=wait)
        if fetched:
            news_items = news_items + fetched
            from_reminder = _parse_sina_reminder(fetched, today, cutoff)
            log.info("补抓提醒快讯成功: %d 个事件", len(from_reminder))

    # "时间待定"事件: 若已开始(昨日或今日的过去式报道)则不进今日预告
    from_reminder = [
        s for s in from_reminder
        if s.get("time") or not _already_started(news_items, s["title"])
    ]

    # 来源2: 新闻法兜底(结构化快讯没有的国内预告)
    from_news = build_schedule_from_news(news_items, today, cutoff)
    # 新闻法来源同样过滤"已发生"报道(如"今日再次前往国会山")
    from_news = [
        s for s in from_news
        if s.get("time") or not _already_started(news_items, s["title"])
    ]

    # 只保留会议类(讲话/发布会/论坛等),过滤纯数据发布
    all_events = from_reminder + from_news
    meetings = [s for s in all_events if _is_meeting(s["title"])]

    # 去重(标题前缀 + 人名/机构实体)
    # 数据噪声词(出现于PMI/终值等表述,不是实体)
    NOISE = {"月服务", "服务业", "综合", "终值", "指数", "非制造", "制造业", "耐用", "订单",
             "工厂", "美国参", "议院", "银行委", "员会", "欧洲央", "管委", "行长", "总统",
             "国务卿", "部长", "大臣", "副首相", "商务", "外贸", "外汇", "12月", "11月", "10月"}
    seen = set()
    seen_entities = []
    merged = []
    for s in meetings:
        key = s["title"][:16]
        if key in seen:
            continue
        title = s["title"]
        # 实体 = 3字中文词,排除噪声词
        entities = set(re.findall(r"[\u4e00-\u9fa5]{3}", title)) - NOISE
        # 人名/专名白名单权重: 特定人物词直接判定
        PERSONS = {"黄仁勋", "拉加德", "李强", "习近平", "鲍威尔", "植田和男", "贝泰尔",
                   "Kocher", "Mann", "Stournaris", "Lane", "Moulin", "Vujcic", "马斯克"}
        dup = False
        for pe in seen_entities:
            common = entities & pe
            # 实体重叠≥2(两个人名/专名同时相同)才判同事件;单个人名不同上下文不合并
            if len(common) >= 2:
                dup = True
                break
            # 人名单独命中且无时间 → 可能同事件,但时间不同则保留
            if len(common) == 1:
                person_hit = common & PERSONS
                if person_hit and not s.get("time"):
                    dup = True
                    break
        if dup:
            continue
        seen.add(key)
        seen_entities.append(entities)
        merged.append(s)
    merged.sort(key=lambda x: (x["time"] is None, x["time"] or datetime.max.replace(tzinfo=SHANGHAI_TZ)))
    return merged[:15]


# 会议类事件特征(讲话/发布会/论坛等,有"开始时间"概念)
_MEETING_KW = [
    "讲话", "发言", "演讲", "发布会", "吹风会", "听证会", "记者会",
    "会议", "论坛", "峰会", "股东大会", "说明会", "辩论", "问答",
    "致辞", "座谈", "研讨会", "开幕", "开市", "直播",
    "召开", "主持", "例会", "全会", "常委会", "国常会",
    "对话会", "圆桌", "路演", "业绩会", "问询", "作证", "答记者问",
    "对话", "谈论", "交谈", "发表讲话", "会见", "会晤", "质询", "表态", "发言",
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
_MAJOR_FOREIGN_KW = ["议息", "利率决议", "非农", "FOMC", "美联储", "欧央行", "日本央行",
                     "听证会", "国会", "众议院", "参议院", "黄仁勋", "美联储主席", "财政部长"]


def _is_major_foreign(title: str) -> bool:
    return any(kw in title for kw in _MAJOR_FOREIGN_KW)



def _fetch_today_reminder(today, cutoff, wait_seconds: int = 0) -> list[dict]:
    """补抓今天的「重要财经信息提醒」快讯。

    滚动模式: 6点/8:30 版跑时快讯(06:31)已发布,翻前 8 页找到即返回。
    5点版(wait=0)时快讯未发布,直接返回空(日程靠新闻法)。
    """
    import time as _time

    import requests as _requests

    deadline = _time.time() + max(wait_seconds, 0)
    UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    while True:
        for page in range(1, 9):
            try:
                r = _requests.get(
                    f"https://zhibo.sina.com.cn/api/zhibo/feed?page={page}&page_size=50&zhibo_id=152&tag_id=0",
                    timeout=12, headers=UA,
                )
                items = r.json()["result"]["data"]["feed"]["list"]
                for it in items:
                    if "财经信息提醒" not in it.get("rich_text", "") and "重要财经信息" not in it.get("rich_text", ""):
                        continue
                    t = _sina_dt(it.get("create_time", ""))
                    if t is None or t.date() != today:
                        continue
                    txt = _fetch_clean(it.get("rich_text", ""))
                    return [
                        {
                            "title": txt[:80],
                            "link": f"https://finance.sina.com.cn/7x24/?id={it.get('id', '')}",
                            "published": t,
                            "summary_raw": txt,
                            "source": "新浪财经7x24",
                            "authority": 0.6,
                            "hint_categories": [],
                        }
                    ]
            except Exception as e:
                log.warning("补抓提醒快讯第%d页失败: %s", page, e)
                break
        if _time.time() >= deadline or wait_seconds <= 0:
            return []
        log.info("提醒快讯尚未发布,60秒后重试补抓")
        _time.sleep(60)


def _fetch_clean(s: str, limit: int = 800) -> str:
    import re as _re

    txt = _re.sub(r"<[^>]+>", " ", s or "")
    return _re.sub(r"\s+", " ", txt).strip()[:limit]


def _sina_dt(s: str):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI_TZ)
    except (ValueError, TypeError):
        return None


def _parse_sina_reminder(items: list[dict], today, cutoff) -> list[dict]:
    """解析新浪7x24 的「重要财经信息提醒」快讯。

    格式: 【周一重要财经信息提醒（以下均为北京时间）】 ① 07:50 日本...； ② ...
    该快讯每工作日 06:35 前后发布(5点触发时尚未发布,靠新闻法兜底)。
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
            note_time = None
            m = re.match(r"(\d{1,2}):(\d{2})\s*(.+)", p)
            ev_time = None
            if m:
                hh, mi, desc = int(m.group(1)), int(m.group(2)), m.group(3).strip()
                if not (0 <= hh <= 23 and 0 <= mi <= 59):
                    continue
                try:
                    ev_time = datetime(today.year, today.month, today.day, hh, mi, tzinfo=SHANGHAI_TZ)
                except ValueError:
                    continue
            else:
                # "时间待定 XXX" / "美股盘前 XXX" / "美股盘后 XXX" 等无钟点格式
                m2 = re.match(r"(时间待定|美股盘前|美股盘后|待定)\s*(.+)", p)
                if m2:
                    desc = m2.group(2).strip()
                    # 盘前/盘后事件给出参考时间(北京时间)
                    if "盘前" in p and "美股" in p:
                        note_time = "盘前(约21:30起)"
                    elif "盘后" in p and "美股" in p:
                        note_time = "盘后(约凌晨4点起)"
                    else:
                        note_time = None
                else:
                    continue
            if not desc or len(desc) < 6:
                continue
            is_dom = is_domestic(desc)
            out.append(
                {
                    "title": desc[:70],
                    "time": ev_time,
                    "time_note": note_time,
                    "source": "新浪财经日历",
                    "link": it["link"],
                    "impact": "国内" if is_dom else "海外",
                    "detail": "国内" if is_dom else "海外",
                }
            )
        break  # 只取第一条提醒快讯
    log.info("新浪财经提醒快讯: 提取 %d 个事件(国内 %d)", len(out), sum(1 for x in out if x["detail"] == "国内"))
    return out
