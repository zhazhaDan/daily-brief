#!/usr/bin/env python3
"""把 data/archive/*.md 渲染成静态站点（GitHub Pages 用）。

- index.html: 简报卡片列表（按日期倒序，含当日要闻预览）
- briefs/<date>.html: 单日简报（卡片式新闻流）
无第三方依赖，避免 CI 里装 mkdocs。
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

STYLE = """
:root{--accent:#c0392b;--blue:#0a5c99;--bg:#f7f8fa;--card:#fff;--border:#e8eaed;--text:#1f2329;--muted:#6b7280}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,'PingFang SC','Segoe UI','HarmonyOS Sans',sans-serif;background:var(--bg);color:var(--text);line-height:1.75;padding:24px 16px 60px}
.wrap{max-width:800px;margin:0 auto}
a{color:var(--blue);text-decoration:none}
a:hover{text-decoration:underline}

/* ---------- 首页 ---------- */
.hero{background:linear-gradient(135deg,#b71c1c 0%,#d84315 60%,#ef6c00 100%);color:#fff;border-radius:16px;padding:32px 28px;margin-bottom:28px;position:relative;overflow:hidden}
.hero::after{content:"";position:absolute;right:-40px;top:-40px;width:180px;height:180px;border-radius:50%;background:rgba(255,255,255,.08)}
.hero h1{font-size:26px;font-weight:700;letter-spacing:1px}
.hero p{opacity:.9;font-size:14px;margin-top:8px}
.hero .stats{display:flex;gap:24px;margin-top:18px}
.hero .stat b{display:block;font-size:20px}
.hero .stat span{font-size:12px;opacity:.85}

.list-head{display:flex;justify-content:space-between;align-items:baseline;margin:0 4px 14px}
.list-head h2{font-size:18px}
.list-head span{color:var(--muted);font-size:13px}

.card{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:20px 22px;margin-bottom:14px;transition:box-shadow .15s,transform .15s;display:block;color:var(--text)}
.card:hover{box-shadow:0 6px 24px rgba(0,0,0,.08);transform:translateY(-1px);text-decoration:none}
.card .date{display:flex;align-items:center;gap:10px}
.card .date b{font-size:19px}
.card .date .new{background:var(--accent);color:#fff;font-size:11px;padding:1px 8px;border-radius:99px}
.card .date span{color:var(--muted);font-size:12.5px}
.card .preview{color:var(--muted);font-size:13.5px;margin-top:8px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.card .tags{margin-top:10px;display:flex;flex-wrap:wrap;gap:6px}
.card .tag{background:#eef4fa;color:var(--blue);font-size:11.5px;padding:2px 9px;border-radius:99px}

.foot{margin-top:36px;text-align:center;color:var(--muted);font-size:12.5px}
.foot a{color:var(--muted)}

/* ---------- 刷新控件 ---------- */
.refresh-row{display:flex;align-items:center;gap:12px;margin:-14px 4px 18px;transition:transform .2s}
.btn-refresh{background:var(--card);border:1.5px solid var(--accent);color:var(--accent);font-size:13.5px;font-weight:600;padding:7px 18px;border-radius:99px;cursor:pointer;transition:all .15s}
.btn-refresh:hover{background:var(--accent);color:#fff}
.btn-refresh:disabled{opacity:.55;cursor:wait}
.update-status{color:var(--muted);font-size:12.5px}

/* ---------- 详情页 ---------- */
.back{display:inline-block;margin-bottom:14px;color:var(--muted);font-size:13.5px;padding:6px 14px 6px 10px;background:var(--card);border:1px solid var(--border);border-radius:99px}
.back:hover{color:var(--blue);text-decoration:none}
.head{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:22px 24px;margin-bottom:20px}
.head h2{font-size:21px;padding:0;border:none}
.head .win{color:var(--muted);font-size:13px;margin-top:6px}
.sec{margin:26px 0 10px;font-size:17px;font-weight:700;padding-left:12px;border-left:4px solid var(--accent)}
.cat{margin:20px 0 10px;color:var(--blue);font-size:15px;font-weight:700;display:flex;align-items:center;gap:8px}
.cat::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--blue)}
.news{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px 18px;margin-bottom:12px}
.news .t{font-size:15.5px;font-weight:650;line-height:1.5}
.news .m{color:var(--muted);font-size:12.5px;margin-top:6px;display:flex;flex-wrap:wrap;gap:4px 14px}
.news .s{margin-top:8px;font-size:14px;color:#333}
.news .links{margin-top:10px;font-size:13px}
.star{color:#e8a33d;letter-spacing:1px}
.snap{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:12px 18px;margin-bottom:8px;font-size:14.5px;line-height:1.9}
.snap b{color:var(--text)}
.themes{background:linear-gradient(135deg,#fff8f0,#fdf2f0);border:1px solid #f3d9c8;border-radius:12px;padding:10px 16px;margin:0 0 14px;font-size:13.5px;color:#8a4b2a}
.themes b{color:#c0392b}
.sched{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 18px;margin-bottom:10px;display:flex;gap:14px;align-items:baseline}
.sched .tm{font-variant-numeric:tabular-nums;font-weight:700;color:var(--accent);min-width:48px;font-size:15px}
.sched .tx{font-size:14px;flex:1}
.sched .im{color:var(--muted);font-size:12px;white-space:nowrap}
.note{margin-top:30px;padding-top:16px;border-top:1px solid var(--border);color:var(--muted);font-size:12.5px;text-align:center}
@media(max-width:560px){
 body{padding:14px 10px 40px}
 .hero{padding:24px 20px;border-radius:14px}
 .hero h1{font-size:21px}
 .hero .stats{gap:16px}
 .card{padding:16px}
 .head{padding:18px}
 .news{padding:14px}
}
"""

PAGE = """<!doctype html>
<html lang="zh">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>__STYLE__</style>
</head>
<body>
<div class="wrap">
__BODY__
</div>
</body></html>"""

STAR = '<span class="star">★</span>'


def inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank">\1</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return t


def md_to_html(md: str) -> str:
    out = []
    buf_news: dict | None = None
    current_cat = ""

    def flush_news():
        nonlocal buf_news
        if buf_news:
            out.append(_news_html(buf_news))
            buf_news = None

    lines = md.splitlines()
    i = 0
    in_sched = False
    in_snapshot = False
    while i < len(lines):
        s = lines[i].rstrip()
        i += 1
        if not s.strip():
            continue

        if s.startswith("# "):
            flush_news()
            in_sched = False
            title = s[2:].replace("每日经济简报 · ", "")
            out.append(f'<div class="head"><h2>☕ {inline(title)}</h2>')
            continue
        if s.startswith("> 今日主线"):
            out.append(f'<div class="themes">{inline(s[2:])}</div>')
            continue
        if s.startswith("> "):
            out.append(f'<p class="win">🕒 {inline(s[2:])}</p></div>')
            continue
        if s.startswith("## "):
            flush_news()
            name = s[3:]
            in_sched = "日程" in name
            in_snapshot = "盘面速览" in name
            out.append(f'<div class="sec">{inline(name)}</div>')
            continue
        if s.startswith("### "):
            flush_news()
            current_cat = s[4:]
            out.append(f'<div class="cat">{inline(current_cat)}</div>')
            continue
        if s.strip() == "---":
            flush_news()
            continue
        if s.lstrip().startswith("- "):
            content = s.lstrip()[2:]
            if in_sched:
                # 日程行: - 09:05｜日本BOJ Gov Ueda Speaks（重要度:高） [来源](url)
                flush_news()
                m = re.match(r"(\S+?)｜(.+)$", content)
                if m:
                    tm, rest = m.group(1), m.group(2)
                    im = re.search(r"（重要度[:：]([^）]+)）", rest)
                    imp = im.group(1) if im else ""
                    body_txt = re.sub(r"（重要度[:：][^）]+）", "", rest).strip()
                    out.append(
                        f'<div class="sched"><div class="tm">{inline(tm)}</div>'
                        f'<div class="tx">{inline(body_txt)}</div></div>'
                    )
                else:
                    out.append(f'<div class="sched"><div class="tm">--</div><div class="tx">{inline(content)}</div></div>')
            else:
                # 新闻标题行: 开一条新闻卡片
                flush_news()
                buf_news = {"title": content.strip().strip("*"), "cat": current_cat, "lines": []}
            continue
        # 盘面速览数据行 → 快照卡片
        if in_snapshot and s.strip() and not s.startswith(">"):
            import re as _re2

            txt = inline(s.strip())
            # 红绿着色: (-x.xx%) 红, (+x.xx%) 绿
            txt = _re2.sub(r"\(([-+])([\d.]+)%\)", lambda m: f'<span style="color:{"#c0392b" if m.group(1)=="+" else "#2e7d32"};font-weight:700">({m.group(1)}{m.group(2)}%)</span>', txt)
            out.append(f'<div class="snap">{txt}</div>')
            continue
        if s.startswith("> 今日主线"):
            out.append(f'<div class="themes">{inline(s[2:])}</div>')
            continue
        # 新闻卡片内的附属行
        if buf_news is not None:
            buf_news["lines"].append(s)
        elif s.startswith("*") and s.endswith("*"):
            out.append(f'<p class="note">{inline(s.strip("*"))}</p>')

    flush_news()
    return "\n".join(out)


def _news_html(n: dict) -> str:
    meta_html = []
    summary = ""
    links_html = []
    others = ""
    star_count = 0
    for ln in n["lines"]:
        t = ln.strip()
        if t.startswith("来源：") or t.startswith("来源:"):
            # 来源行可能同时含"重要度 ★★★"(同格式),拆出来分开展示
            m_star = re.search(r"重要度\s*(★+)", t)
            if m_star:
                star_count = len(m_star.group(1))
                t = re.sub(r"\s*\|\s*重要度\s*★+", "", t)
            meta_html.append(inline(t))
        elif m := re.search(r"重要度\s*(★+)", t):
            star_count = len(m.group(1))
        elif t.startswith("[原文]"):
            links_html.append(inline(t))
        elif t.startswith("其他来源"):
            others = inline(t)
        elif t:
            summary = inline(t)
    stars = STAR * star_count if star_count else ""
    meta_line = " &nbsp;·&nbsp; ".join(f'<span>{m}</span>' for m in meta_html)
    body = f"""
<div class="news">
  <div class="t">{inline(n['title'])}</div>
  <div class="m">{meta_line}{(' <span class="star">' + '★' * star_count + '</span>') if star_count else ''}</div>
  {f'<div class="s">{summary}</div>' if summary else ''}
  <div class="links">{' '.join(links_html)} {others}</div>
</div>"""
    return body


def build_index(files: list[Path], outp: Path) -> None:
    # 取最新一期的预览
    preview = ""
    latest_tags = []
    if files:
        md = files[0].read_text(encoding="utf-8")
        # 找第一条新闻标题作为预览
        m = re.search(r"(?m)^- \*\*(.+?)\*\*", md)
        if m:
            preview = m.group(1)
        cats = re.findall(r"(?m)^### (.+)$", md)
        latest_tags = cats[:5]
        n_news = md.count("\n- **") + len(re.findall(r"(?m)^- \*\*", md))

    items = []
    for idx, f in enumerate(files):
        date = f.stem
        y, m, d = date.split("-")
        weekday = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][
            __import__("datetime").date(int(y), int(m), int(d)).weekday()
        ]
        new_badge = '<span class="new">最新</span>' if idx == 0 else ""
        md = f.read_text(encoding="utf-8")
        m2 = re.search(r"(?m)^- \*\*(.+?)\*\*", md)
        pv = m2.group(1) if m2 else ""
        n = md.count("\n- **") + len(re.findall(r"(?m)^- \*\*", md))
        cats = re.findall(r"(?m)^### (.+)$", md)
        tags = "".join(f'<span class="tag">{c}</span>' for c in cats[:4])
        items.append(
            f'<a class="card" href="briefs/{date}.html">'
            f'<div class="date"><b>{y}年{int(m)}月{int(d)}日</b><span>{weekday}</span>{new_badge}'
            f'<span style="margin-left:auto">{n}条</span></div>'
            f'<div class="preview">{html.escape(pv, quote=False)}</div>'
            f'<div class="tags">{tags}</div></a>'
        )

    n_total = sum(
        (f.read_text(encoding="utf-8").count("\n- **") + len(re.findall(r"(?m)^- \*\*", f.read_text(encoding="utf-8"))))
        for f in files
    )
    body = f"""
<div class="hero">
  <h1>📊 每日经济简报</h1>
  <p>每天 08:35 · 隔夜经济要闻 + 国内日程预告 · Asia/Shanghai</p>
  <div class="stats">
    <div class="stat"><b>{len(files)}</b><span>期简报</span></div>
    <div class="stat"><b>08:35</b><span>每日更新</span></div>
    <div class="stat"><b>50</b><span>条上限</span></div>
  </div>
</div>
<div class="refresh-row">
  <button id="btn-refresh" class="btn-refresh" onclick="doRefresh()">⟳ 刷新</button>
  <span id="status" class="update-status">检查更新中…</span>
</div>
<div class="list-head"><h2>往期简报</h2><span>共 {len(files)} 期</span></div>
{"".join(items)}
<p class="foot">由 GitHub Actions 自动生成 · 数据来自公开 RSS · <a href="https://github.com/zhazhaDan/daily-brief" target="_blank">源码</a></p>
<script>
(function() {{
  var pulling = false, startX = 0, startY = 0;

  function setStatus(txt, ok) {{
    var el = document.getElementById('status');
    if (el) {{
      el.textContent = txt;
      el.style.color = ok === true ? '#2e7d32' : (ok === false ? '#c0392b' : 'var(--muted)');
    }}
  }}

  // 轻量新鲜度检查: fetch meta.json (字节级小,无解析成本)
  function checkMeta(quiet) {{
    fetch('meta.json?nocache=' + Date.now(), {{cache: 'no-store'}})
      .then(function(r) {{ return r.json(); }})
      .then(function(meta) {{
        var cur = document.querySelector('.card .date b');
        var curDate = cur ? (cur.textContent.match(/\\d+/g) || []) : [];
        var curStr = curDate.length >= 3
          ? curDate[0] + '-' + (curDate[1].length < 2 ? '0' + curDate[1] : curDate[1]) + '-' + (curDate[2].length < 2 ? '0' + curDate[2] : curDate[2])
          : '';
        if (meta.latest && curStr && meta.latest !== curStr) {{
          setStatus('发现新版 (' + meta.latest + ')，自动加载…', true);
          setTimeout(function() {{ location.reload(true); }}, 500);
        }} else if (!quiet) {{
          setStatus('已是最新 · ' + meta.built_at + ' 生成', true);
        }}
      }})
      .catch(function() {{ /* 静默 */ }});
  }}
  // 页面切回前台时自动检查(用户从微信/别处切回浏览器标签)
  document.addEventListener('visibilitychange', function() {{
    if (document.visibilityState === 'visible') {{ checkMeta(true); }}
  }});
  // 每 5 分钟轮询一次(页面挂着不管也会发现新版)
  setInterval(function() {{ checkMeta(true); }}, 300000);

  window.doRefresh = function() {{
    var btn = document.getElementById('btn-refresh');
    if (btn) {{ btn.disabled = true; btn.textContent = '⟳ 刷新中…'; }}
    setStatus('正在获取最新内容…', null);
    // 加时间戳参数绕过缓存
    fetch('index.html?nocache=' + Date.now(), {{cache: 'no-store'}})
      .then(function(r) {{ return r.text(); }})
      .then(function(htmlText) {{
        // 解析最新一期日期
        var m = htmlText.match(/briefs\\/(\\d{{4}}-\\d{{2}}-\\d{{2}})\\.html/);
        var latest = m ? m[1] : '';
        // 对比当前页面显示的最新期
        var cur = document.querySelector('.card .date b');
        var curDate = cur ? (cur.textContent.match(/\\d+/g) || []) : [];
        var curStr = curDate.length >= 3
          ? curDate[0] + '-' + (curDate[1].length < 2 ? '0' + curDate[1] : curDate[1]) + '-' + (curDate[2].length < 2 ? '0' + curDate[2] : curDate[2])
          : '';
        if (latest && latest !== curStr) {{
          setStatus('发现新版 (' + latest + ')，正在加载…', true);
          setTimeout(function() {{ location.reload(true); }}, 600);
        }} else {{
          setStatus('已是最新 (' + latest + ') · ' + new Date().toLocaleTimeString('zh-CN', {{hour:'2-digit', minute:'2-digit'}}) + ' 检查', true);
          if (btn) {{ btn.disabled = false; btn.textContent = '⟳ 刷新'; }}
        }}
      }})
      .catch(function() {{
        setStatus('检查失败，网络问题', false);
        if (btn) {{ btn.disabled = false; btn.textContent = '⟳ 刷新'; }}
      }});
  }};

  // 手机下拉刷新(页面顶部向下拉超过 70px 触发)
  document.addEventListener('touchstart', function(e) {{
    if (window.scrollY <= 0) {{
      pulling = true; startY = e.touches[0].clientY;
    }} else {{ pulling = false; }}
  }}, {{passive: true}});
  document.addEventListener('touchmove', function(e) {{
    if (!pulling) return;
    var dy = e.touches[0].clientY - startY;
    var row = document.querySelector('.refresh-row');
    if (row && dy > 0) {{
      row.style.transform = 'translateY(' + Math.min(dy * 0.4, 40) + 'px)';
    }}
  }}, {{passive: true}});
  document.addEventListener('touchend', function(e) {{
    if (!pulling) return;
    var dy = (e.changedTouches[0].clientY || 0) - startY;
    var row = document.querySelector('.refresh-row');
    if (row) row.style.transform = '';
    if (dy > 70) {{ doRefresh(); }}
    pulling = false;
  }}, {{passive: true}});

  // 页面加载完成后自动检查一次
  window.addEventListener('load', function() {{ setTimeout(doRefresh, 800); }});
}})();
</script>"""
    (outp / "index.html").write_text(
        PAGE.replace("__STYLE__", STYLE).replace("__TITLE__", "每日经济简报").replace("__BODY__", body),
        encoding="utf-8",
    )


def main(archive_dir: str, out_dir: str) -> None:
    arch = Path(archive_dir)
    outp = Path(out_dir)
    (outp / "briefs").mkdir(parents=True, exist_ok=True)

    files = sorted(arch.glob("*.md"), reverse=True)
    for f in files:
        date = f.stem
        md = f.read_text(encoding="utf-8")
        body = md_to_html(md)
        back = '<a class="back" href="../index.html">← 返回列表</a>'
        note = '<p class="note">本简报由程序自动生成 · 数据来自公开 RSS · 请以原文为准</p>'
        (outp / "briefs" / f"{date}.html").write_text(
            PAGE.replace("__STYLE__", STYLE).replace("__TITLE__", f"每日经济简报 {date}").replace("__BODY__", back + body + note),
            encoding="utf-8",
        )
    build_index(files, outp)

    # meta.json: 轻量新鲜度标记(页面 JS fetch 它判断是否有新简报)
    import datetime as dt
    import json

    meta = {
        "latest": files[0].stem if files else "",
        "total": len(files),
        "built_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    (outp / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    print(f"site built: {len(files)} briefs -> {outp}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/archive", sys.argv[2] if len(sys.argv) > 2 else "site")
