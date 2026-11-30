#!/usr/bin/env python3
"""把 data/archive/*.md 渲染成静态站点（GitHub Pages 用）。

- index.html: 简报列表（按日期倒序）
- briefs/<date>.html: 单日简报（Markdown 极简转 HTML）
无第三方依赖，避免 CI 里装 mkdocs。
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path


def md_to_html(md: str) -> str:
    out = []
    in_list = False

    def close_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in md.splitlines():
        s = line.rstrip()
        if not s.strip():
            close_list()
            continue
        # 行内: 链接/加粗
        def inline(t: str) -> str:
            t = html.escape(t, quote=False)
            t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank">\1</a>', t)
            t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
            t = re.sub(r"^\s*>\s*(.*)$", r"\1", t)
            return t

        if s.startswith("# "):
            close_list()
            out.append(f"<h2>{inline(s[2:])}</h2>")
        elif s.startswith("## "):
            close_list()
            out.append(f"<h3>{inline(s[3:])}</h3>")
        elif s.startswith("### "):
            close_list()
            out.append(f"<h4>{inline(s[4:])}</h4>")
        elif s.startswith("> "):
            close_list()
            out.append(f'<p class="meta">{inline(s[2:])}</p>')
        elif s.strip() == "---":
            close_list()
            out.append("<hr/>")
        elif s.lstrip().startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline(s.lstrip()[2:])}</li>")
        elif s.startswith("*") and s.endswith("*") and not s.startswith("**"):
            close_list()
            out.append(f'<p class="meta">{inline(s.strip("*"))}</p>')
        else:
            close_list()
            out.append(f"<p>{inline(s)}</p>")
    close_list()
    return "\n".join(out)


PAGE = """<!doctype html>
<html lang="zh">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
 body{{font-family:-apple-system,'PingFang SC','Segoe UI',sans-serif;max-width:760px;margin:24px auto;padding:0 16px;color:#222;line-height:1.75}}
 h2{{border-bottom:2px solid #d43d33;padding-bottom:8px}}
 h4{{margin:18px 0 6px;color:#0a5c99}}
 .meta{{color:#666;font-size:13px}}
 ul{{padding-left:20px}} li{{margin:10px 0}}
 a{{color:#0a5c99}}
 .idx li{{margin:6px 0}}
</style></head>
<body>
{body}
<p class="meta"><a href="../index.html">← 返回列表</a></p>
</body></html>"""


def main(archive_dir: str, out_dir: str) -> None:
    arch = Path(archive_dir)
    outp = Path(out_dir)
    (outp / "briefs").mkdir(parents=True, exist_ok=True)

    files = sorted(arch.glob("*.md"), reverse=True)
    links = []
    for f in files:
        date = f.stem
        md = f.read_text(encoding="utf-8")
        body = md_to_html(md)
        (outp / "briefs" / f"{date}.html").write_text(
            PAGE.format(title=f"每日经济简报 {date}", body=body), encoding="utf-8"
        )
        n = md.count("\n- **") + md.count("\n- ")
        links.append(f'<li><a href="briefs/{date}.html">{date}</a></li>')

    idx_body = "<h2>每日经济简报</h2><ul class='idx'>" + "".join(links) + "</ul>"
    (outp / "index.html").write_text(
        PAGE.format(title="每日经济简报", body=idx_body), encoding="utf-8"
    )
    print(f"site built: {len(files)} briefs -> {outp}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/archive", sys.argv[2] if len(sys.argv) > 2 else "site")
