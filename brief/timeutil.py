"""时间处理：全部统一到 Asia/Shanghai 的 aware datetime。

关键规则：
- 新闻是否落入窗口，一律先把发布时间转成上海时区再比较（不用 UTC 直接比）。
- 用标准库 zoneinfo（pytz 的 tz 对象直接 replace 会产生 +08:06 的 LMT 偏移，弃用）。
"""
from __future__ import annotations

import datetime as dt
import re
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import feedparser

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
UTC = dt.timezone.utc


def now_sh() -> dt.datetime:
    return dt.datetime.now(UTC).astimezone(SHANGHAI_TZ)


_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.(\d+))?"
    r"(Z|[+-]\d{2}:?\d{2})?$"
)


def _iso(s: str) -> dt.datetime | None:
    m = _ISO_RE.match(s)
    if not m:
        return None
    y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
    sec = int(m.group(6) or 0)
    tz_s = m.group(8)
    naive = dt.datetime(y, mo, d, h, mi, sec)
    if tz_s == "Z":
        tz = UTC
    elif tz_s:
        sign = 1 if tz_s[0] == "+" else -1
        digits = tz_s[1:].replace(":", "")
        tz = dt.timezone(sign * dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:])))
    else:
        return None  # 无时区信息，交给调用方决定
    return naive.replace(tzinfo=tz)


def _naive_as(naive: dt.datetime, default_tz: str) -> dt.datetime:
    tz = UTC if default_tz == "utc" else SHANGHAI_TZ
    return naive.replace(tzinfo=tz)


def parse_datetime(s: str | None, default_tz: str = "shanghai") -> dt.datetime | None:
    """解析发布时间字符串 → 上海时区 aware datetime。

    default_tz: 'shanghai' | 'utc'，仅当字符串完全没有时区信息时使用。
    """
    if not s:
        return None
    s = s.strip()

    # 0) 中文格式 2026年11月27日 06:00（先于英文月份容错，避免 "26日" 被误读成月份）
    m = re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{2})", s)
    if m:
        y, mo, d, h, mi = (int(x) for x in m.groups())
        return _naive_as(dt.datetime(y, mo, d, h, mi), default_tz).astimezone(SHANGHAI_TZ)

    # 1) ISO（含 Z / ±offset）
    t = _iso(s)
    if t is not None:
        return t.astimezone(SHANGHAI_TZ)

    # 2) RFC822（email 风格，常带 +0000 / GMT / 无尾巴）
    has_tz_tail = bool(re.search(r"(?:[+-]\d{4}|GMT|UTC|Z)\s*$", s, re.I))
    try:
        t = parsedate_to_datetime(s)
    except Exception:
        t = None
    if t is not None:
        if t.tzinfo is None and not has_tz_tail:
            # RFC822 无时区尾巴 → 按源约定解释
            return _naive_as(t, default_tz).astimezone(SHANGHAI_TZ)
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        return t.astimezone(SHANGHAI_TZ)

    # 3) feedparser 容错（英文月份等）
    try:
        struct = feedparser.datetimes._parse_date(s)
        if struct:
            naive = dt.datetime(*struct[:6])
            if has_tz_tail:
                return naive.replace(tzinfo=UTC).astimezone(SHANGHAI_TZ)
            return _naive_as(naive, default_tz).astimezone(SHANGHAI_TZ)
    except Exception:
        pass
    # 5) 无分隔符数字串 202611270600
    m = re.match(r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?$", s)
    if m:
        y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
        sec = int(m.group(6) or 0)
        return _naive_as(dt.datetime(y, mo, d, h, mi, sec), default_tz).astimezone(SHANGHAI_TZ)
    return None


def entry_published_sh(entry, default_tz: str = "shanghai") -> dt.datetime | None:
    """从 feedparser entry 提取发布时间 → 上海时区。优先 published > updated。"""
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            t = parse_datetime(raw, default_tz)
            if t is not None:
                return t
    return None


def in_window(t: dt.datetime, start: dt.datetime, end: dt.datetime) -> bool:
    """左闭右开：start <= t < end。naive 的 t 按上海时区补齐。"""
    if t.tzinfo is None:
        t = t.replace(tzinfo=SHANGHAI_TZ)
    t = t.astimezone(SHANGHAI_TZ)
    return start <= t < end


def fmt_sh(t: dt.datetime) -> str:
    return t.astimezone(SHANGHAI_TZ).strftime("%m-%d %H:%M")
