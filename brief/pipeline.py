"""主管线：fetch → 窗口过滤 → LLM 加工 → 去重 → 排序截断 → 渲染 → 幂等 → 推送。"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from brief import dedup, llm, push, render, schedule, state
from brief.config import Settings
from brief.fetch import fetch_source
from brief.timeutil import fmt_sh

log = logging.getLogger("brief.pipeline")


def fetch_all(settings: Settings) -> list[dict]:
    """并发抓全部启用源；单源失败/0 条不影响整体。"""
    from brief.config import Window

    active = [s for s in settings.sources if s.enabled]
    # 先算窗口起点(新浪7x24 翻页需要)
    as_of = getattr(settings, "as_of", None) or __import__("brief.timeutil", fromlist=["now_sh"]).now_sh()
    window_start, _ = settings.window.range_for(as_of)

    all_items: list[dict] = []
    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch_source, s, window_start): s.name for s in active}
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                items = fut.result()
                all_items.extend(items)
                if not items:
                    failed.append(name)
            except Exception as e:  # 双保险
                log.warning("源[%s]异常: %s", name, e)
                failed.append(name)
    log.info(
        "抓取完成: %d/%d 个源有产出, 共 %d 条; 无产出源: %s",
        len(active) - len(failed), len(active), len(all_items), failed or "无",
    )
    return all_items


def run_daily_brief(settings: Settings, force: bool = False, dry_run: bool = False, no_push: bool = False) -> dict:
    """主入口。返回结果 dict 便于测试和 CLI 输出。"""
    as_of = getattr(settings, "as_of", None) or __import__("brief.timeutil", fromlist=["now_sh"]).now_sh()
    date_str = as_of.strftime("%Y-%m-%d")

    window_start, window_end = settings.window.range_for(as_of)
    log.info("简报日期=%s 窗口=[%s, %s) 上海时间", date_str, window_start, window_end)

    # 滚动补全模式（5点/6点/8点半多次触发）：
    # - 无 marker → 首次生成（窗口终点=触发时刻-30min，动态）
    # - 有 marker 且新窗口终点 > 已生成 → 补全（重新生成+重推）
    # - 有 marker 且新窗口终点 ≤ 已生成 → 跳过（内容不会变多）
    import os as _os

    if not force and not state.need_regenerate(settings.state_dir, date_str, window_end):
        log.info("今日(%s)已生成且窗口终点未扩大(≤%s)，跳过", date_str, window_end)
        return {"skipped": True, "date": date_str, "reason": "window_not_extended"}

    # 时间门禁：只在 05:00 后生成（凌晨前的触发等 5 点档）
    gate_h = int(_os.environ.get("BRIEF_AFTER_HOUR", "5"))
    gate_m = int(_os.environ.get("BRIEF_AFTER_MINUTE", "0"))
    if not dry_run and (as_of.hour, as_of.minute) < (gate_h, gate_m) and _os.environ.get("BRIEF_FORCE", "") != "1":
        log.info("时间门禁: %02d:%02d 早于 %02d:%02d,跳过等待推送时刻", as_of.hour, as_of.minute, gate_h, gate_m)
        return {"skipped": True, "date": date_str, "reason": "before_gate_time"}

    # 1) 抓取
    all_items = fetch_all(settings)

    # 2) 窗口过滤（用发布时间，不用抓取时间）
    window_items = [it for it in all_items if _in_w(it, window_start, window_end)]
    log.info("窗口过滤: %d -> %d 条", len(all_items), len(window_items))

    # 2.5) 深度抓取：对重点政策/央行新闻拉原文正文（失败静默降级用 RSS 摘要）
    from brief.fetch import deep_fetch, needs_deep_dive

    deep_n = 0
    for it in window_items:
        if needs_deep_dive(it["title"]):
            dt_text = deep_fetch(it["link"])
            if dt_text:
                # 两路内容合并去重: RSS 摘要 + 原文正文(可能互补,RSS 有导语,原文有细节)
                rss = it.get("summary_raw", "")
                merged = f"{rss}\n{dt_text}" if rss not in dt_text else dt_text
                it["deep_text"] = merged
                deep_n += 1
    log.info("深度抓取: %d 条重点新闻获取原文正文", deep_n)

    # 3) 日程预告（用全量池 + 07:00 前已公开的约束）
    schedule_items = schedule.build_schedule(all_items, window_end.date(), window_end=window_end)

    # 4) LLM 加工（失败自动降级）
    # 成本控制: 先去重 + 规则预筛快照,把候选压到 LLM_CANDIDATES(默认200)再喂 LLM
    from brief.llm import _is_market_snapshot

    pre = [i for i in window_items if not _is_market_snapshot(i["title"])]
    pre = dedup.dedup(pre)
    llm_cap = __import__("os").environ.get("LLM_CANDIDATES", "200")
    cap = int(llm_cap) if llm_cap.isdigit() else 200
    # 候选也分时段均衡(否则早期的进不了 LLM)
    candidates = _select_balanced(pre, cap) if len(pre) > cap else pre
    log.info("LLM 候选压缩: 窗口%d -> 预筛%d -> LLM处理%d", len(window_items), len(pre), len(candidates))
    enriched = llm.enrich(candidates, settings)

    # 5) 过滤非经济/广告/标题党
    econ_items = [it for it in enriched if it.get("is_econ", True)]
    log.info("内容过滤: %d -> %d 条", len(enriched), len(econ_items))

    # 6) 去重合并
    merged = dedup.dedup(econ_items)

    # 7) 截断到 max 条: 分时段选取,保证全天覆盖(避免单一时段霸屏)
    top = _select_balanced(merged, settings.max_news)
    log.info("去重 %d -> %d, 截断后 %d 条", len(econ_items), len(merged), len(top))

    # 8) 渲染(含盘面速览)
    from brief.market_snapshot import fetch_snapshot, render_markdown as render_snap

    snap = fetch_snapshot()
    snap_md = render_snap(snap)
    md = render.render_markdown(as_of, window_start, window_end, top, schedule_items, snapshot_md=snap_md)
    plain = render.render_plain(md)
    html = render.render_html(md)
    subject = f"每日经济简报 {date_str}"

    # 9) 落盘存档
    arch = state.write_archive(settings.state_dir, date_str, md)
    log.info("存档: %s", arch)

    # 10) 推送
    if no_push or dry_run:
        results = {}
        log.info("dry-run/no-push 模式，未推送")
    else:
        results = push.push_all(settings, subject, md, plain, html)

    # 11) 幂等标记（记录窗口终点，供滚动补全判定）
    if not dry_run:
        state.write_marker(settings.state_dir, date_str, results, len(top), len(schedule_items), window_end=window_end)

    return {
        "skipped": False,
        "date": date_str,
        "window": [str(window_start), str(window_end)],
        "n_fetched": len(all_items),
        "n_in_window": len(window_items),
        "n_news": len(top),
        "n_schedule": len(schedule_items),
        "push": results,
        "archive": str(arch),
        "markdown": md,
    }


def _select_balanced(items: list[dict], total: int) -> list[dict]:
    """分 3 个时段均衡选取,保证 15:00~04:30 全窗口覆盖。

    时段: 早段(15-20点) / 中段(20-02点) / 晚段(02-08:30)
    各时段按(重要度,长文,时间)排序后轮流取,不足的时段由剩余补齐。
    """
    if len(items) <= total:
        return items
    import datetime as dt

    from brief.timeutil import SHANGHAI_TZ

    day_start = items[0]["published"].date() if items else None
    def seg(it):
        h = it["published"].hour
        # 15-20 → 早段(昨日盘后) ; 20-02 → 中段(欧美盘) ; 02-08 → 晚段(今晨)
        if 15 <= h < 20: return 0
        if h >= 20 or h < 2: return 1
        return 2

    def rank(x):
        imp = x.get("importance", 0)
        rich = 2 if len(x.get("summary_raw", "")) > 150 else (1 if len(x["title"]) > 30 else 0)
        # 段内时间升序: 早段从15点取到19点,晚段从凌晨取到早晨 → 时段内部也覆盖
        return (-imp, -rich, x["published"].timestamp())

    buckets = {0: [], 1: [], 2: []}
    for it in items:
        buckets[seg(it)].append(it)
    for b in buckets.values():
        b.sort(key=rank)

    out = []
    # 轮流取(3段均衡)
    idx = {0: 0, 1: 0, 2: 0}
    while len(out) < total:
        picked = False
        for s in (0, 1, 2):
            if idx[s] < len(buckets[s]):
                out.append(buckets[s][idx[s]])
                idx[s] += 1
                picked = True
                if len(out) >= total:
                    break
        if not picked:
            break
    return out


def _in_w(it: dict, start, end) -> bool:
    from brief.timeutil import in_window

    return in_window(it["published"], start, end)
