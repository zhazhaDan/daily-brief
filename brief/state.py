"""幂等状态：STATE_DIR/<date>.marker + <date>.md 存档。

滚动补全模式（5点/6点/8点半多次触发）：
- marker 记录「已生成的窗口终点」
- 新触发时窗口终点 > 已生成的 → 重新生成（补全）
- 新触发时窗口终点 ≤ 已生成的（内容不会变多）→ 跳过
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


def get_window_end(state_dir: Path, date_str: str) -> str | None:
    """读 marker 里已生成的窗口终点(ISO 字符串)。无 marker 返回 None。"""
    p = marker_path(state_dir, date_str)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("window_end")
    except Exception:
        return None


def need_regenerate(state_dir: Path, date_str: str, new_window_end) -> bool:
    """滚动补全判定: 新窗口终点晚于已生成的 → 需要重跑。

    new_window_end: 新的窗口终点(datetime 或 ISO 字符串)
    """
    old = get_window_end(state_dir, date_str)
    if old is None:
        return True  # 从未生成
    try:
        from datetime import datetime as _dt

        old_dt = _dt.fromisoformat(old) if isinstance(old, str) else old
        new_dt = _dt.fromisoformat(str(new_window_end)) if isinstance(new_window_end, str) else new_window_end
        # 宽松比较(不同 tz 表示转时间戳)
        return new_dt.timestamp() > old_dt.timestamp() + 60  # 至少晚1分钟才算扩大
    except Exception:
        return True  # 解析失败视为需要重跑(宁多勿漏)


def write_marker(state_dir: Path, date_str: str, push_results: dict, n_news: int, n_schedule: int, window_end=None) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    p = marker_path(state_dir, date_str)
    tmp = p.with_suffix(".tmp")
    data = {
        "date": date_str,
        "sent_at_utc": datetime.now(timezone.utc).isoformat(),
        "push_results": push_results,
        "n_news": n_news,
        "n_schedule": n_schedule,
    }
    if window_end is not None:
        data["window_end"] = str(window_end)
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp.replace(p)  # 原子替换
    log.info("幂等标记已写入: %s (窗口终点 %s)", p, window_end)


def write_archive(state_dir: Path, date_str: str, md: str) -> Path:
    p = archive_path(state_dir, date_str)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(md, encoding="utf-8")
    return p
