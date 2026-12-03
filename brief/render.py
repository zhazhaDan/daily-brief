"""渲染：Markdown → 各渠道格式。纯字符串拼装，无外部依赖。"""
from __future__ import annotations

from collections import defaultdict

from brief.timeutil import fmt_sh

CATEGORY_ORDER = ["宏观数据", "货币与政策", "市场与行情", "行业与公司", "国际市场"]



def render_markdown(brief_date, window_start, window_end, news: list[dict], schedule: list[dict], snapshot_md: str = "") -> str:
    """生成 Markdown 正文。news 已按重要度截断。"""
    lines = []
    d = brief_date.strftime("%Y年%m月%d日")
    lines.append(f"# 每日经济简报 · {d}")
    lines.append("")
    lines.append(
        f"> 统计窗口：{fmt_sh(window_start)} ～ {fmt_sh(window_end)}（北京时间，左闭右开）"
    )
    lines.append("")
    if snapshot_md:
        lines.append(snapshot_md)
        lines.append("")
    # 今日主线(板块聚类)
    themes = cluster_themes(news)
    themes_md = render_themes_md(themes)
    if themes_md:
        lines.append(themes_md)

    # ---------- 隔夜新闻 ----------
    lines.append("## 一、隔夜新闻")
    lines.append("")
    if not news:
        lines.append("**隔夜无重要经济新闻。**")
        lines.append("")
    else:
        by_cat: dict[str, list] = defaultdict(list)
        for it in news:
            by_cat[it["category"]].append(it)
        for cat in CATEGORY_ORDER:
            items = by_cat.get(cat)
            if not items:
                continue
            lines.append(f"### {cat}")
            lines.append("")
            for it in items:
                lines.append(f"- **{it['title']}**")
                meta = [f"来源：{it['source']}", f"发布 {fmt_sh(it['published'])}"]
                if it.get("importance"):
                    meta.append(f"重要度 {'★' * it['importance']}")
                lines.append("  ")
                lines.append(f"  {' | '.join(meta)}")
                lines.append(f"  {it['summary']}")
                lines.append(f"  [原文]({it['link']})")
                if it.get("others"):
                    others = "、".join(
                        f"[{o['source']}]({o['link']})" for o in it["others"][:3]
                    )
                    lines.append(f"  其他来源：{others}")
                lines.append("")

    # ---------- 今日日程 ----------
    lines.append("## 二、今日日程预告")
    lines.append("")
    if not schedule:
        lines.append("今日暂无已公开预告的重要经济事件。")
    else:
        for s in schedule:
            t = s["time"].strftime("%H:%M") if s.get("time") else (s.get("time_note") or "今日·时间待公布")
            lines.append(
                f"- {t}｜{s['title']} [来源]({s['link']})"
            )
    lines.append("")
    lines.append("---")
    lines.append(
        f"*本简报由程序自动生成，共 {len(news)} 条新闻 / {len(schedule)} 条日程。"
        "数据来自公开 RSS，请以原文为准。*"
    )
    return "\n".join(lines)


def render_plain(md: str) -> str:
    """Markdown → 纯文本（微信/飞书文本消息用）。"""
    import re

    txt = md
    # 去链接语法，保留 URL 本身
    txt = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1：\2", txt)
    # 去加粗
    txt = txt.replace("**", "")
    # # 转成【】
    txt = re.sub(r"^### (.+)$", r"【\1】", txt, flags=re.M)
    txt = re.sub(r"^## (.+)$", r"■ \1", txt, flags=re.M)
    txt = re.sub(r"^# (.+)$", r"━━ \1 ━━", txt, flags=re.M)
    return txt


def render_html(md: str, items_html: str = "") -> str:
    """Markdown → 简单 HTML（邮件用）。用极简转换，避免引入依赖。"""
    import html as h
    import re

    out = ['<html><body style="font-family:-apple-system,Segoe UI,PingFang SC;max-width:680px;margin:0 auto;color:#222;line-height:1.7">']
    for block in md.split("\n\n"):
        b = block.strip()
        if not b:
            continue
        if b.startswith("# "):
            out.append(f"<h2>{h.escape(b[2:])}</h2>")
        elif b.startswith("## "):
            out.append(f"<h3>{h.escape(b[3:])}</h3>")
        elif b.startswith("### "):
            out.append(f"<h4>{h.escape(b[4:])}</h4>")
        elif b.startswith("> "):
            out.append(f"<p style='color:#666;font-size:13px'>{h.escape(b[2:])}</p>")
        elif b.startswith("- "):
            out.append("<ul>")
            for li in re.findall(r"(?m)^- (.+)$", b):
                li2 = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', li)
                li2 = li2.replace("**", "<b>").replace("**", "</b>")
                # 粗糙但够用：奇偶替换 <b></b>
                parts = li2.split("<b>")
                li2 = parts[0] + "".join(
                    ("<b>" + p.replace("</b>", "", 0).replace("**", "</b>", 1)) if i else p
                    for i, p in enumerate(parts[1:])
                )
                li2 = li2.replace("**", "</b>")
                out.append(f"<li style='margin:8px 0'>{li2}</li>")
            out.append("</ul>")
        elif b.startswith("---"):
            out.append("<hr/>")
        else:
            out.append(f"<p>{h.escape(b)}</p>")
    out.append("</body></html>")
    return "\n".join(out)


# ---------- 板块聚类 ----------
# 主题词 -> 显示名(按股民习惯)
_THEME_MAP = {
    "AI": ["AI", "人工智能", "大模型", "算力", "ChatGPT", "英伟达", "NVIDIA", "黄仁勋", "OpenAI", "Anthropic", "Claude", "GPU", "芯片", "半导体", "台积电", "光模块", "CPO"],
    "半导体": ["芯片", "半导体", "台积电", "中芯", "光刻", "晶圆", "存储"],
    "新能源车": ["新能源车", "电动汽车", "比亚迪", "特斯拉", "锂电池", "宁德时代", "充电桩", "固态电池"],
    "地产": ["房地产", "楼市", "住房", "住建", "房价", "房贷", "万科", "城中村"],
    "金融/券商": ["券商", "银行", "保险", "证监会", " IPO", "公募", "两融", "北向"],
    "医药": ["医药", "创新药", "疫苗", "医保", "CXO", "集采"],
    "消费": ["消费", "白酒", "食品", "零售", "免税", "餐饮"],
    "央行/货币": ["央行", "降准", "降息", "加息", "LPR", "货币政策", "逆回购", "美联储", "欧央行", "日本央行"],
    "宏观数据": ["GDP", "CPI", "PPI", "PMI", "非农", "社融", "失业率", "进出口"],
    "政策": ["国常会", "政治局", "发改委", "财政部", "一揽子", "增量政策", "稳增长"],
}


def cluster_themes(news: list[dict]) -> list[dict]:
    """按主题词聚类新闻,返回 [{name, count, titles}...] 按条数降序。"""
    results = []
    for theme, kws in _THEME_MAP.items():
        hits = []
        for it in news:
            text = it["title"] + " " + it.get("summary", "")
            if any(k in text for k in kws):
                hits.append(it)
        if len(hits) >= 2:
            results.append({"name": theme, "count": len(hits), "titles": [h["title"] for h in hits[:3]]})
    results.sort(key=lambda x: -x["count"])
    return results[:5]


def render_themes_md(themes: list[dict]) -> str:
    """渲染今日主线板块(给正文头部)。"""
    if not themes:
        return ""
    parts = []
    for t in themes:
        parts.append(f"**{t['name']}**({t['count']}条)")
    lines = ["> 今日主线:" + " · ".join(parts), ""]
    return "\n".join(lines)
