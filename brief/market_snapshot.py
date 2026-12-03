"""盘面速览:昨日收盘数据(指数/成交/两融)。

数据源:东方财富公开接口(免费无key)。
抓取失败返回 None,渲染时跳过该行(容错)。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import requests

from brief.timeutil import SHANGHAI_TZ

log = logging.getLogger("brief.market")

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def _get(session, url, tries: int = 3):
    """带重试的 GET(东财接口偶发断连)。"""
    import time as _time

    last = None
    for i in range(tries):
        try:
            return session.get(url, timeout=12)
        except Exception as e:
            last = e
            _time.sleep(2)
    raise last


def _fetch_indices_eastmoney(s) -> tuple[dict, float] | None:
    """东财指数接口。

    成交额口径: 上证指数(沪全市场) + 深证综指(深全市场)。
    注意: 深证成指(399001)只是成分股,统计全市场要用深证综指(399106)!
    """
    r = _get(
        s,
        "https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2"
        "&fields=f2,f3,f6,f12,f13,f14&secids=1.000001,0.399106,0.399006,0.399001",
    )
    diff = r.json()["data"]["diff"]
    idx = {}
    total_amt = 0.0
    for q in diff:
        name = q["f14"]
        idx[name] = {"close": q["f2"], "chg": q["f3"]}
        if q["f12"] in ("000001", "399106"):
            total_amt += q.get("f6", 0)
    return idx, total_amt


def _fetch_indices_tencent(s) -> tuple[dict, float] | None:
    """腾讯行情接口(东财限流时的备胎)。GBK 编码,~ 分隔。"""
    r = _get(s, "https://qt.gtimg.cn/q=sh000001,sz399001,sz399106,sz399006")
    text = r.content.decode("gbk", "ignore")
    idx = {}
    total_amt = 0.0
    import re as _re

    for line in text.strip().split(";"):
        m = _re.search(r'v_(?:sh|sz)(\d+)="([^"]+)"', line)
        if not m:
            continue
        fields = m.group(2).split("~")
        if len(fields) < 40:
            continue
        # 字段: 1名称 3当前 4涨跌额 5涨跌幅 6昨收 ... 37成交额(万元)
        name = fields[1]
        close = float(fields[3])
        chg = float(fields[32]) if len(fields) > 32 and fields[32] else 0.0
        amount = float(fields[37]) * 1e4 if len(fields) > 37 and fields[37] else 0.0  # 万元→元
        idx[name] = {"close": close, "chg": chg}
        if m.group(1) in ("000001", "399106"):
            total_amt += amount
    return idx, total_amt


def fetch_snapshot() -> dict | None:
    """抓昨日盘面:指数收盘+两市成交+两融余额。失败返回 None。

    双源容错: 东财失败自动切腾讯。
    """
    s = requests.Session()
    s.headers.update(UA)
    out: dict = {}

    # 1) 指数: 东财 → 腾讯
    indices = None
    for fetcher, src in [(_fetch_indices_eastmoney, "东财"), (_fetch_indices_tencent, "腾讯")]:
        try:
            result = fetcher(s)
            if result and result[0]:
                indices, total_amt = result
                log.info("指数来源: %s", src)
                break
        except Exception as e:
            log.warning("指数抓取失败(%s): %s", src, e)
    if not indices:
        return None
    out["indices"] = indices
    out["total_amount"] = total_amt

    # 2) 两融余额(独立失败不影响指数)
    # 注意字段口径: RZRQYE=两融余额(元,全市场); NEW 不是总余额(是某分项,曾误用)
    try:
        r2 = _get(
            s,
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?reportName=RPTA_RZRQ_LSHJ&columns=ALL&pageSize=2&pageNumber=1"
            "&sortColumns=dim_date&sortTypes=-1",
        )
        rows = (r2.json().get("result") or {}).get("data") or []
        if rows and len(rows) >= 2:
            cur, prev = rows[0], rows[1]
            ye = cur.get("RZRQYE") or 0          # 元
            ye_prev = prev.get("RZRQYE") or 0
            chg = (ye - ye_prev) / ye_prev * 100 if ye_prev else None
            out["rzrq"] = {
                "date": cur.get("DIM_DATE", "")[:10],
                "balance": ye / 1e12,            # 万亿
                "chg_pct": chg,                  # %
            }
    except Exception as e:
        log.warning("两融抓取失败: %s", e)

    log.info("盘面速览: %s", {k: (v if k != "indices" else "ok") for k, v in out.items()})
    return out


def render_markdown(snap: dict | None) -> str:
    """渲染盘面速览(给 markdown 正文头部)。失败返回空串。"""
    if not snap:
        return ""
    lines = ["## 📈 盘面速览", ""]
    idx = snap.get("indices", {})
    parts = []
    for name in ("上证指数", "深证成指", "创业板指"):
        # 深证成指点位展示,成交额口径是深证综指(全市场)
        d = idx.get(name)
        if not d:
            continue
        chg = d["chg"]
        arrow = "🔴" if chg < 0 else "🟢"
        parts.append(f"{arrow}{name} {d['close']:.2f} ({chg:+.2f}%)")
    lines.append("　".join(parts))
    amt = snap.get("total_amount", 0)
    if amt > 1e11:
        lines.append(f"　两市成交 **{amt / 1e12:.2f} 万亿**")
    rz = snap.get("rzrq")
    if rz and rz.get("balance"):
        lines.append(
            f"　两融余额 **{rz['balance']:.2f} 万亿**({rz['chg_pct']:+.2f}%, {rz['date']})"
        )
    lines.append("")
    return "\n".join(lines)
