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

    # 幂等检查（未 force 且已推送过 → 直接返回）
    if not force and state.already_sent(settings.state_dir, date_str):
        log.info("今日(%s)已推送过，幂等跳过", date_str)
        return {"skipped": True, "date": date_str, "reason": "already_sent"}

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
    schedule_items = schedule.build_schedule(all_items, window_end.date())

    # 4) LLM 加工（失败自动降级）
    enriched = llm.enrich(window_items, settings)

    # 5) 过滤非经济/广告/标题党
    econ_items = [it for it in enriched if it.get("is_econ", True)]
    log.info("内容过滤: %d -> %d 条", len(enriched), len(econ_items))

    # 6) 去重合并
    merged = dedup.dedup(econ_items)

    # 7) 截断到 max 条（按重要度，超出截断）
    top = merged[: settings.max_news]
    log.info("去重 %d -> %d, 截断后 %d 条", len(econ_items), len(merged), len(top))

    # 8) 渲染
    md = render.render_markdown(as_of, window_start, window_end, top, schedule_items)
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

    # 11) 幂等标记（推送成功与否都写，避免 LLM/网络故障时反复重发；--force 重跑时只在 dry_run 下允许）
    if not dry_run:
        state.write_marker(settings.state_dir, date_str, results, len(top), len(schedule_items))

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


def _in_w(it: dict, start, end) -> bool:
    from brief.timeutil import in_window

    return in_window(it["published"], start, end)
