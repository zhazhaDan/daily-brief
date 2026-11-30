"""幂等状态：STATE_DIR/<date>.marker + <date>.md 存档。

规则：
- 生成简报成功后写 marker 文件（原子写）
- 下次运行读到 marker → 跳过推送（除非 --force，但 --force 也只在 --dry-run 下允许）
- GitHub Actions 上 STATE_DIR 指向仓库内 data/，通过 git commit 持久化
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("brief.state")


def marker_path(state_dir: Path, date_str: str) -> Path:
    return state_dir / f"{date_str}.marker.json"


def archive_path(state_dir: Path, date_str: str) -> Path:
    return state_dir / "archive" / f"{date_str}.md"


def already_sent(state_dir: Path, date_str: str) -> bool:
    return marker_path(state_dir, date_str).exists()


def write_marker(state_dir: Path, date_str: str, push_results: dict, n_news: int, n_schedule: int) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    p = marker_path(state_dir, date_str)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {
                "date": date_str,
                "sent_at_utc": datetime.now(timezone.utc).isoformat(),
                "push_results": push_results,
                "n_news": n_news,
                "n_schedule": n_schedule,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    tmp.replace(p)  # 原子替换
    log.info("幂等标记已写入: %s", p)


def write_archive(state_dir: Path, date_str: str, md: str) -> Path:
    p = archive_path(state_dir, date_str)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(md, encoding="utf-8")
    return p
