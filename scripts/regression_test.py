#!/usr/bin/env python3
"""回归测试: 历史修过的所有问题,防止复发。CI 部署前跑。"""
import sys, datetime as dt
sys.path.insert(0, '.')
from brief.timeutil import parse_datetime, in_window, SHANGHAI_TZ
from brief.config import Window
from brief.dedup import dedup, norm_url
from brief.llm import _is_market_snapshot
from brief.schedule import _is_meeting, is_domestic, _has_other_date, _extract_event_time

FAIL = 0
def check(name, cond):
    global FAIL
    if not cond:
        FAIL += 1
        print(f"  FAIL {name}")

w = Window()
start, end = w.range_for(dt.datetime(2026, 12, 2, 9, 0, tzinfo=SHANGHAI_TZ))
check("窗口左端=昨日15:00", start == dt.datetime(2026, 12, 1, 15, 0, tzinfo=SHANGHAI_TZ))
check("窗口右端=动态上限08:30(9点触发)", end == dt.datetime(2026, 12, 2, 8, 30, tzinfo=SHANGHAI_TZ))
check("14:59排除", not in_window(parse_datetime("2026-12-01 14:59:00", "shanghai"), start, end))
check("15:00保留", in_window(parse_datetime("2026-12-01 15:00:00", "shanghai"), start, end))
check("08:29保留", in_window(parse_datetime("2026-12-02 08:29:00", "shanghai"), start, end))

# 滚动补全: 不同触发时刻的动态终点
start5, end5 = w.range_for(dt.datetime(2026, 12, 2, 5, 0, tzinfo=SHANGHAI_TZ))
check("5点触发→终点04:30", end5 == dt.datetime(2026, 12, 2, 4, 30, tzinfo=SHANGHAI_TZ))
start6, end6 = w.range_for(dt.datetime(2026, 12, 2, 6, 0, tzinfo=SHANGHAI_TZ))
check("6点触发→终点05:30", end6 == dt.datetime(2026, 12, 2, 5, 30, tzinfo=SHANGHAI_TZ))
start83, end83 = w.range_for(dt.datetime(2026, 12, 2, 8, 30, tzinfo=SHANGHAI_TZ))
check("8:30触发→终点08:00", end83 == dt.datetime(2026, 12, 2, 8, 0, tzinfo=SHANGHAI_TZ))
check("UTC换算", not in_window(parse_datetime("2026-12-01T06:59:00Z", "utc"), start, end))

today = dt.date(2026, 12, 2)
check("中文时间今日上午9时", _extract_event_time("今日上午9时召开", today).hour == 9)
check("时间待定对话会=会议", _is_meeting("李强举行1+10对话会"))
check("PMI非会议", not _is_meeting("中国11月PMI公布"))
check("德国CPI海外", not is_domestic("德国11月CPI初值"))
check("过去日期排除", _has_other_date("11月27日召开的会议", today))
check("新浪id不合并", norm_url("https://finance.sina.com.cn/7x24/?id=1") != norm_url("https://finance.sina.com.cn/7x24/?id=2"))
check("A股收盘=快照", _is_market_snapshot("A股收盘，上证指数跌0.58%"))
check("公司业绩非快照", not _is_market_snapshot("迈威尔科技：数据中心营收同比增长75%"))
check("国常会非快照", not _is_market_snapshot("国常会部署一揽子政策"))

t1 = dt.datetime(2026, 12, 1, 20, 0, tzinfo=SHANGHAI_TZ)
items = [
    {"title": "美联储公布11月会议纪要：多数官员支持放缓加息", "link": "https://w.cn/1", "published": t1, "source": "A", "authority": 0.8, "summary_raw": "", "importance": 4},
    {"title": "美联储11月会议纪要公布 支持放缓加息步伐", "link": "https://c.com/a", "published": t1 + dt.timedelta(minutes=10), "source": "B", "authority": 0.7, "summary_raw": "", "importance": 4},
    {"title": "完全无关的另一条新闻", "link": "https://w.cn/2", "published": t1, "source": "C", "authority": 0.6, "summary_raw": "", "importance": 2},
]
out = dedup(items)
check("同事件合并3→2", len(out) == 2)
check("主来源=高权威", out[0]["source"] == "A")

print(f"\n回归: {'ALL PASS' if FAIL == 0 else f'{FAIL} FAILED'}")
sys.exit(1 if FAIL else 0)
