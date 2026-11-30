"""渲染：Markdown → 各渠道格式。纯字符串拼装，无外部依赖。"""
from __future__ import annotations

from collections import defaultdict

from brief.timeutil import fmt_sh

CATEGORY_ORDER = ["宏观数据", "货币与政策", "市场与行情", "行业与公司", "国际市场"]



def render_markdown(brief_date, window_start, window_end, news: list[dict], schedule: list[dict]) -> str:
    """生成 Markdown 正文。news 已按重要度截断。"""
    lines = []
    d = brief_date.strftime("%Y年%m月%d日")
    lines.append(f"# 每日经济简报 · {d}")
    lines.append("")
    lines.append(
        f"> 统计窗口：{fmt_sh(window_start)} ～ {fmt_sh(window_end)}（北京时间，左闭右开）"
    )
    lines.append("")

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
            t = s["time"].strftime("%H:%M") if s.get("time") else "时间待定"
            detail = f"（{s['detail']}）" if s.get("detail") else ""
            lines.append(
                f"- {t}｜{s['title']}{detail} [来源]({s['link']})"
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
