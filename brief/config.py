"""配置加载：环境变量 + sources.yaml。

约定：
- 所有密钥只从环境变量读取，绝不写进代码或 yaml。
- TZ 固定 Asia/Shanghai；时间窗口参数可按需覆盖（自测用）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

try:  # python-dotenv 可选，本地调试方便
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

from brief.timeutil import SHANGHAI_TZ, now_sh

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCES_FILE = BASE_DIR / "sources.yaml"

# ---------- 环境变量 ----------
ENV_LLM_API_KEY = "LLM_API_KEY"
ENV_LLM_BASE_URL = "LLM_BASE_URL"
ENV_LLM_MODEL = "LLM_MODEL"

# 推送渠道（全部可选，配哪个推哪个）
ENV_SMTP_HOST = "SMTP_HOST"
ENV_SMTP_PORT = "SMTP_PORT"
ENV_SMTP_USER = "SMTP_USER"
ENV_SMTP_PASS = "SMTP_PASS"
ENV_MAIL_TO = "MAIL_TO"

ENV_TG_TOKEN = "TELEGRAM_BOT_TOKEN"
ENV_TG_CHAT = "TELEGRAM_CHAT_ID"

ENV_FEISHU_WEBHOOK = "FEISHU_WEBHOOK_URL"

ENV_WECOM_WEBHOOK = "WECOM_WEBHOOK_URL"  # 微信（企业微信机器人 webhook，个人微信最稳妥的自动化方式）

ENV_STATE_DIR = "STATE_DIR"  # 幂等状态目录；默认 data/


@dataclass
class Window:
    """统计窗口：昨天 15:00 → 今天 05:00（Asia/Shanghai，左闭右开）。"""

    start_hour: int = 15  # 昨天
    start_minute: int = 0
    end_hour: int = 8  # 今天(上限08:30)
    end_minute: int = 30
    dynamic: bool = True  # 滚动补全模式: 终点=触发时刻-30min,下限04:30

    def range_for(self, d_sh: Any) -> tuple:
        """d_sh: 上海时区「今天」任意时刻。返回 (start, end) 上海时区 aware datetimes。

        动态模式(5点/6点/8点半滚动补全): 终点 = 触发时刻-30分钟,下限04:30上限08:30。
        """
        import datetime as dt

        d = d_sh.date()
        start = dt.datetime(d.year, d.month, d.day, self.start_hour, self.start_minute, tzinfo=SHANGHAI_TZ) - dt.timedelta(days=1)
        if getattr(self, "dynamic", False):
            # 动态终点: 触发时刻 - 30分钟(给数据留余量),夹在 [04:30, 08:30]
            cand = d_sh - dt.timedelta(minutes=30)
            floor = dt.datetime(d.year, d.month, d.day, 4, 30, tzinfo=SHANGHAI_TZ)
            cap = dt.datetime(d.year, d.month, d.day, self.end_hour, self.end_minute, tzinfo=SHANGHAI_TZ)
            end = max(floor, min(cand, cap))
        else:
            end = dt.datetime(d.year, d.month, d.day, self.end_hour, self.end_minute, tzinfo=SHANGHAI_TZ)
        return start, end


@dataclass
class SourceCfg:
    name: str
    url: str
    authority: float = 0.5
    timezone: str = ""  # utc / shanghai / 空
    categories: list = field(default_factory=list)
    fetch_timeout: int = 15
    max_items: int = 40
    enabled: bool = True
    type: str = ""  # 适配器类型: sina724 / eastmoney / 空(RSS)
    max_pages: int = 55  # sina724 翻页深度


def load_sources(path: str | Path = SOURCES_FILE) -> list[SourceCfg]:
    data: dict = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    defaults = data.get("defaults", {}) or {}
    out = []
    for raw in data.get("sources", []):
        # 兼容 enabled / enable 两种写法
        enabled = raw.get("enabled", raw.get("enable", True))
        out.append(
            SourceCfg(
                name=raw["name"],
                url=raw["url"],
                authority=float(raw.get("authority", 0.5)),
                timezone=raw.get("timezone", "") or "",
                categories=list(raw.get("categories", []) or []),
                fetch_timeout=int(raw.get("fetch_timeout", defaults.get("fetch_timeout", 15))),
                max_items=int(raw.get("max_items_per_source", defaults.get("max_items_per_source", 40))),
                enabled=bool(enabled),
                type=raw.get("type", "") or "",
                max_pages=int(raw.get("max_pages", defaults.get("sina724_max_pages", 40))),
            )
        )
    return out


@dataclass
class Settings:
    llm_api_key: str | None
    llm_base_url: str
    llm_model: str

    smtp_host: str | None
    smtp_port: int
    smtp_user: str | None
    smtp_pass: str | None
    mail_to: str | None

    tg_token: str | None
    tg_chat: str | None

    feishu_webhook: str | None
    wecom_webhook: str | None

    state_dir: Path
    window: Window
    max_news: int = 50
    as_of: object = None  # 模拟运行时刻(--as-of);None=当前时间

    sources: list = field(default_factory=list)


def _env_int(name: str, default: int) -> int:
    v = (os.environ.get(name) or "").strip()
    if not v:
        return default
    try:
        return int(v)
    except ValueError:
        return default


def load_settings(argv: list[str] | None = None) -> Settings:
    """从环境变量 + sources.yaml 装配 Settings。

    argv 支持少量 CLI 覆盖（供自测）：如 --as-of "2026-11-27T07:30:00+08:00"
    """
    as_of = now_sh()
    if argv:
        import argparse

        p = argparse.ArgumentParser(add_help=False)
        p.add_argument("--as-of", dest="as_of", default=None, help="模拟运行时刻(ISO 格式,含时区)")
        p.add_argument("--window-start", dest="ws", default=None, help="覆盖窗口起点,如 15:00")
        p.add_argument("--window-end", dest="we", default=None, help="覆盖窗口终点,如 07:00")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--no-push", action="store_true")
        p.add_argument("--force", action="store_true", help="忽略幂等标记强制重跑（不推送重复）")
        args, _ = p.parse_known_args(argv)
        if args.as_of:
            from datetime import datetime

            as_of = datetime.fromisoformat(args.as_of)
            if as_of.tzinfo is None:
                as_of = as_of.replace(tzinfo=SHANGHAI_TZ)
            as_of = as_of.astimezone(SHANGHAI_TZ)
        ws = args.ws or None
        we = args.we or None
    else:
        args = None
        ws = we = None

    w = Window()
    if ws:
        h, m = ws.split(":")[:2]
        w.start_hour, w.start_minute = int(h), int(m)
    if we:
        h, m = we.split(":")[:2]
        w.end_hour, w.end_minute = int(h), int(m)

    state_dir = Path(os.environ.get(ENV_STATE_DIR, BASE_DIR / "data"))

    return Settings(
        llm_api_key=os.environ.get(ENV_LLM_API_KEY) or None,
        llm_base_url=os.environ.get(ENV_LLM_BASE_URL) or "https://api.openai.com/v1",
        llm_model=os.environ.get(ENV_LLM_MODEL) or "gpt-4o-mini",
        smtp_host=os.environ.get(ENV_SMTP_HOST) or None,
        smtp_port=_env_int(ENV_SMTP_PORT, 465),
        smtp_user=os.environ.get(ENV_SMTP_USER) or None,
        smtp_pass=os.environ.get(ENV_SMTP_PASS) or None,
        mail_to=os.environ.get(ENV_MAIL_TO) or None,
        tg_token=os.environ.get(ENV_TG_TOKEN) or None,
        tg_chat=os.environ.get(ENV_TG_CHAT) or None,
        feishu_webhook=os.environ.get(ENV_FEISHU_WEBHOOK) or None,
        wecom_webhook=os.environ.get(ENV_WECOM_WEBHOOK) or None,
        state_dir=state_dir,
        window=w,
        sources=load_sources(),
        max_news=_env_int("MAX_NEWS", 50),
        as_of=as_of,
    )


# --as-of 已直接挂到 Settings.as_of 字段


def settings_with_as_of(s: Settings, as_of) -> Settings:
    s.as_of = as_of
    return s
