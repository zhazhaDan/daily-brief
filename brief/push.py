"""推送渠道：邮件 / Telegram / 飞书 / 微信(企业微信机器人)。

每个渠道独立 try/except：一个渠道失败只记日志，不影响其他渠道。
全部渠道都未配置 → 只落盘不推送（本地开发模式）。
"""
from __future__ import annotations

import logging

import requests

log = logging.getLogger("brief.push")

MAIL_SUBJECT = "每日经济简报 {date}"


# ---------------- 邮件 ----------------
def push_mail(settings, subject: str, html: str) -> bool:
    import smtplib
    from email.header import Header
    from email.mime.text import MIMEText

    if not (settings.smtp_host and settings.smtp_user and settings.smtp_pass and settings.mail_to):
        log.info("邮件渠道未配置，跳过")
        return False
    try:
        msg = MIMEText(html, "html", "utf-8")
        msg["Subject"] = Header(subject, "utf-8")
        msg["From"] = settings.smtp_user
        msg["To"] = settings.mail_to
        port = settings.smtp_port
        if port == 465:
            server = smtplib.SMTP_SSL(settings.smtp_host, port, timeout=30)
        else:
            server = smtplib.SMTP(settings.smtp_host, port, timeout=30)
            server.starttls()
        server.login(settings.smtp_user, settings.smtp_pass)
        server.sendmail(settings.smtp_user, settings.mail_to.split(","), msg.as_string())
        server.quit()
        log.info("邮件已发送 → %s", settings.mail_to)
        return True
    except Exception as e:
        log.warning("邮件推送失败: %s", e)
        return False


# ---------------- Telegram ----------------
def push_telegram(settings, text: str) -> bool:
    if not (settings.tg_token and settings.tg_chat):
        log.info("Telegram 渠道未配置，跳过")
        return False
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{settings.tg_token}/sendMessage",
            json={
                "chat_id": settings.tg_chat,
                "text": text[:4000],
                "disable_web_page_preview": True,
            },
            timeout=30,
        )
        resp.raise_for_status()
        log.info("Telegram 已推送")
        return True
    except Exception as e:
        log.warning("Telegram 推送失败: %s", e)
        return False


# ---------------- 飞书 ----------------
def push_feishu(settings, text: str) -> bool:
    if not settings.feishu_webhook:
        log.info("飞书渠道未配置，跳过")
        return False
    try:
        resp = requests.post(
            settings.feishu_webhook,
            json={
                "msg_type": "text",
                "content": {"text": text[:15000]},
            },
            timeout=30,
        )
        resp.raise_for_status()
        # 飞书返回 {"code":0,...} 或 {"StatusCode":0}
        body = resp.json()
        if body.get("code", body.get("StatusCode", 0)) != 0:
            log.warning("飞书返回异常: %s", body)
            return False
        log.info("飞书已推送")
        return True
    except Exception as e:
        log.warning("飞书推送失败: %s", e)
        return False


# ---------------- 企业微信机器人（微信渠道） ----------------
def push_wecom(settings, md: str) -> bool:
    if not settings.wecom_webhook:
        log.info("微信(企微)渠道未配置，跳过")
        return False
    try:
        # 企微 markdown 消息，4096 字节限制
        md_bytes = md.encode("utf-8")
        if len(md_bytes) > 4000:
            md = md[:1300] + "\n…（内容过长已截断）"
        resp = requests.post(
            settings.wecom_webhook,
            json={"msgtype": "markdown", "markdown": {"content": md}},
            timeout=30,
        )
        resp.raise_for_status()
        if resp.json().get("errcode") != 0:
            log.warning("企微返回异常: %s", resp.text)
            return False
        log.info("企微已推送")
        return True
    except Exception as e:
        log.warning("企微推送失败: %s", e)
        return False


def push_all(settings, subject: str, md: str, plain: str, html: str) -> dict[str, bool]:
    results = {
        "mail": push_mail(settings, subject, html),
        "telegram": push_telegram(settings, plain),
        "feishu": push_feishu(settings, plain),
        "wecom": push_wecom(settings, md),
    }
    sent_any = any(results.values())
    log.info("推送结果: %s (any=%s)", results, sent_any)
    return results
