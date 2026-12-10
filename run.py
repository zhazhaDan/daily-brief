#!/usr/bin/env python3
"""CLI 入口。

用法：
  python run.py                    # 正常运行（生成+推送）
  python run.py --dry-run          # 只生成不推送、不写幂等标记
  python run.py --no-push          # 生成+写标记但不推送（调试）
  python run.py --as-of "2026-11-27T07:30:00+08:00"   # 模拟时刻（自测）
  python run.py --window-start 15:00 --window-end 07:00
  python run.py --selftest         # 时间窗口边界自测（见 README）
  python run.py --fetch-check      # 各源连通性检查
"""
from __future__ import annotations

import json
import logging
import sys

from brief.config import load_settings
from brief.pipeline import run_daily_brief
from brief.timeutil import now_sh


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # ---- 子命令 ----
    if "--selftest" in argv:
        return selftest()
    if "--fetch-check" in argv:
        return fetch_check()

    settings = load_settings(argv)
    as_of = getattr(settings, "as_of", None) or now_sh()

    force = "--force" in argv
    dry_run = "--dry-run" in argv
    no_push = "--no-push" in argv

    result = run_daily_brief(settings, force=force, dry_run=dry_run, no_push=no_push)
    if result.get("skipped"):
        print(f"[幂等] {result['date']} 已推送过，跳过")
        return 0
    # 摘要输出（完整 md 已落盘）
    brief_result = {k: v for k, v in result.items() if k != "markdown"}
    print(json.dumps(brief_result, ensure_ascii=False, indent=2, default=str))
    if dry_run:
        print("---- markdown 正文预览 ----")
        print(result["markdown"][:2000])
    return 0


def selftest() -> int:
    """时间窗口边界自测：14:59 排除 / 15:00 保留 / 15:01 保留 / 06:59 保留 / 07:00 排除。"""
    import datetime as dt

    from brief.timeutil import SHANGHAI_TZ, in_window, parse_datetime

    print("=== 时间窗口边界自测 ===")
    print("规则: 昨天15:00 <= t < 今天05:00 (Asia/Shanghai, 左闭右开)")
    print(f"当前上海时间: {now_sh()}")
    print()

    # 用今天的日期构造窗口
    today = now_sh().date()
    start = dt.datetime.combine(today - dt.timedelta(days=1), dt.time(15, 0), tzinfo=SHANGHAI_TZ)
    end = dt.datetime.combine(today, dt.time(5, 0), tzinfo=SHANGHAI_TZ)
    print(f"窗口: [{start}, {end})")
    print()

    yesterday = today - dt.timedelta(days=1)
    cases = [
        (f"{yesterday} 14:59:00 (naive, 上海约定)", f"{yesterday.strftime('%Y-%m-%d')} 14:59:00", "shanghai", False),
        (f"{yesterday} 15:00:00 (左闭边界)", f"{yesterday.strftime('%Y-%m-%d')} 15:00:00", "shanghai", True),
        (f"{yesterday} 15:01:00", f"{yesterday.strftime('%Y-%m-%d')} 15:01:00", "shanghai", True),
        (f"{today} 04:59:00", f"{today.strftime('%Y-%m-%d')} 04:59:00", "shanghai", True),
        (f"{today} 05:00:00 (右开边界)", f"{today.strftime('%Y-%m-%d')} 05:00:00", "shanghai", False),
        # 海外源: UTC 字符串换算
        (f"UTC {yesterday} 06:59 (= 上海14:59, 排除)", f"{yesterday.strftime('%Y-%m-%dT')}06:59:00Z", "utc", False),
        (f"UTC {yesterday} 07:01 (= 上海15:01, 保留)", f"{yesterday.strftime('%Y-%m-%dT')}07:01:00Z", "utc", True),
        (f"UTC {yesterday} 20:29 (= 上海04:29, 保留)", f"{yesterday.strftime('%Y-%m-%dT')}20:29:00Z", "utc", True),
        (f"UTC {today} 21:31 (= 上海05:31, 排除)", f"{yesterday.strftime('%Y-%m-%dT')}21:31:00Z", "utc", False),
    ]
    passed = failed = 0
    for label, raw, tz, want in cases:
        t = parse_datetime(raw, tz)
        got = in_window(t, start, end) if t else None
        ok = got == want
        passed += ok
        failed += not ok
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {label}\n       解析为 {t} → in_window={got} (期望 {want})")
    print()
    print(f"结果: {passed} 通过, {failed} 失败")
    return 0 if failed == 0 else 1


def fetch_check() -> int:
    """逐源连通性检查（不进入主流程）。"""
    from brief.config import load_sources
    from brief.fetch import fetch_source
    from brief.timeutil import fmt_sh

    srcs = load_sources()
    print(f"共 {len(srcs)} 个源（含禁用），逐个检查启用源:\n")
    ok = 0
    for s in srcs:
        status = "OFF" if not s.enabled else "ON "
        if not s.enabled:
            print(f"[{status}] {s.name}  {s.url}")
            continue
        items = fetch_source(s)
        n = len(items)
        ok += n > 0
        sample = items[0]["title"][:30] + "…" if items else "—"
        ts = fmt_sh(items[0]["published"]) if items else ""
        print(f"[{status}] {s.name:12} {n:3} 条  最新: {ts} {sample}")
    print(f"\n可用源: {ok}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
