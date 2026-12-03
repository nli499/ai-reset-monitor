import json
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from html import escape
from pathlib import Path
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

CODEX = "https://codex-reset.com/"
ANTIGRAVITY = "https://antigravityreset.com/"
STATE_FILE = Path(__file__).resolve().parents[1] / "state.json"
TIMEOUT = 20
BEIJING = timezone(timedelta(hours=8))
VARUN_POST = re.compile(r"https://(?:www\.)?(?:x|twitter)\.com/_mohansolo/status/(\d+)(?:[/?#].*)?$", re.I)
PUBLIC_LINK = re.compile(r"https://(?:www\.)?(?:x|twitter)\.com/[\w]+/status/\d+$", re.I)


def fetch(url, payload=None):
    headers = {"User-Agent": "ai-reset-monitor/1.0"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    with urlopen(Request(url, data=data, headers=headers), timeout=TIMEOUT) as response:
        return response.read()


def beijing_time(value):
    if not value:
        return "未知"
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(BEIJING).strftime(
        "%Y-%m-%d %H:%M 北京时间"
    )


def reset_notice(event_id, product, summary, link, source, *, published=None,
                 window=None, probabilities=None, is_signal=False):
    # Classify narrowly; unstructured copy is never a verified time or a completion.
    text = re.sub(r"https?://\S+", "", summary or "")
    ahead = bool(re.search(r"\btomorrow\b", text, re.I) and
                 re.search(r"\breset\b", text, re.I) and
                 not re.search(r"\b(?:no reset|won.t reset|not reset|might reset|could reset|hope to reset)\b", text, re.I))
    done = bool(re.search(
        r"(?:\ball done\b|\breset (?:is |was |has been )?(?:complete(?:d)?|done)\b|"
        r"\b(?:finished|completed) (?:the |this )?reset\b)", text, re.I)
        and not re.search(r"\b(?:not (?:yet )?(?:done|complete)|once (?:it.s )?(?:done|complete)|"
                          r"when (?:it.s )?(?:done|complete)|will be (?:done|complete))\b", text, re.I))
    time = None
    time_label = None
    note = None
    target = (window or {}).get("target_at")
    if target:
        time = beijing_time(target)
        time_label = "预告截止" if window.get("target_kind") == "deadline" else "预告时间"
    elif ahead:
        time_label = "下一轮"
        time = "发帖次日结束前" if re.search(r"\b(?:EOD|end of (?:the )?day)\b", text, re.I) else "发帖次日"
        note = "原帖未明确时区或具体时刻。"
    elif is_signal:
        time_label, time = "预告时间", "未明确"

    if is_signal or time:
        status = "重置预告"
    elif done:
        status = "重置已完成"
    else:
        status = "新公告"
        time_label, time = "重置时间", "未提取"

    probabilities = probabilities or {}
    model = None
    if all(probabilities.get(f"rounded_{hours}h") is not None for hours in (24, 48)):
        model = f"追踪站预测：24 小时 {probabilities['rounded_24h']}% · 48 小时 {probabilities['rounded_48h']}%"
    return {
        "id": str(event_id), "title": f"{product} · {status}",
        "time_label": time_label, "time": time, "note": note,
        "previous": "上一轮：发帖者称已完成" if done and (ahead or target) else None,
        "published": beijing_time(published) if published else None,
        "model": model, "post": link if PUBLIC_LINK.fullmatch(link or "") else None,
        "source": source,
    }


def notification_text(notification, html=False):
    title = notification["title"]
    if "body" in notification:
        # Queued notifications written by an older version must still deliver.
        body = notification["body"]
        return f"<b>{escape(title)}</b>\n\n{escape(body)}" if html else body

    time, label = notification.get("time"), notification.get("time_label")
    facts = []
    if time and label:
        line = f"{label}：{time}"
        facts.append(f"<b>{escape(line)}</b>" if html else line)
    if notification.get("note"):
        facts.append(escape(notification["note"]) if html else notification["note"])

    context = [notification.get("previous"), notification.get("model")]
    if notification.get("published"):
        context.append(f"发布：{notification['published']}")
    context = [escape(line) if html else line for line in context if line]
    links = []
    for label, url in (("查看原帖", notification.get("post")), ("查看追踪站", notification.get("source"))):
        if url:
            links.append(f'<a href="{escape(url, quote=True)}">{label}</a>' if html else f"{label}：{url}")
    sections = []
    if html:
        sections.append(f"<b>{escape(title)}</b>")
    sections += ["\n".join(block) for block in (facts, context) if block]
    if links:
        sections.append((" · " if html else "\n").join(links))
    return "\n\n".join(sections)


def codex_resets():
    timeline = json.loads(fetch(CODEX + "api/timeline?group=reset&limit=50"))
    items = sorted(timeline["events"], key=lambda item: item.get("announced_at") or "")
    return [
        reset_notice(item["id"], "Codex", item.get("summary"), item.get("url"), CODEX,
                     published=item.get("announced_at"))
        for item in items
        if item.get("group") == "reset" and item.get("announcement_state") == "announced"
    ]


def codex_signals():
    forecast = json.loads(fetch(CODEX + "api/forecast"))
    signal = forecast["official_signal"]
    if not signal:
        return []
    window = signal.get("window") or {}
    end = window.get("end_at")
    if end and datetime.fromisoformat(end.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
        return []
    signal_id = signal.get("alert_event_id") or signal.get("tweet_id") or signal.get("url")
    if not signal_id:
        raise ValueError("Codex 预警缺少公告标识")
    return [reset_notice(signal_id, "Codex", signal.get("summary"), signal.get("url"), CODEX,
                         window=window, probabilities=forecast.get("probabilities"), is_signal=True)]


def antigravity_resets():
    soup = BeautifulSoup(fetch(ANTIGRAVITY), "html.parser")
    posts = {}
    for link in soup.find_all("a", href=True):
        match = VARUN_POST.fullmatch(link["href"])
        label = link.get_text(" ", strip=True)
        if not match or label.casefold() != "view post":
            continue
        summary = ""
        for container in link.parents:
            if len(container.find_all("a", href=VARUN_POST)) > 1:
                break
            summary = " ".join(container.stripped_strings).removesuffix(label).strip()
            if re.search(r"\breset", summary, re.I) and re.search(r"\bquota", summary, re.I):
                break
        if not (re.search(r"\breset", summary, re.I) and re.search(r"\bquota", summary, re.I)):
            summary = "Antigravity Reset 收录了新的公开重置公告。"
        post_id = match[1]
        posted_at = datetime.fromtimestamp(((int(post_id) >> 22) + 1288834974657) / 1000, timezone.utc)
        posts[post_id] = reset_notice(
            post_id, "Antigravity", summary,
            f"https://x.com/_mohansolo/status/{post_id}", ANTIGRAVITY,
            published=posted_at.isoformat(),
        )
    if not posts:
        raise ValueError("Antigravity 首页未找到正式公告链接")
    return [posts[post_id] for post_id in sorted(posts, key=int)]


def send_telegram(notification):
    result = json.loads(fetch(
        f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
        {"chat_id": os.environ["TELEGRAM_CHAT_ID"],
         "text": notification_text(notification, html=True),
         "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}},
    ))
    if not result.get("ok"):
        raise ValueError("Telegram API 未接受消息")


def send_email(notification):
    host = os.environ["SMTP_HOST"]
    user = os.environ["SMTP_USER"]
    port = int(os.getenv("SMTP_PORT") or "465")
    recipients = [address.strip() for address in (os.getenv("EMAIL_TO") or user).split(",") if address.strip()]
    message = EmailMessage()
    message["Subject"] = notification["title"]
    message["From"] = user
    message["To"] = ", ".join(recipients)
    message.set_content(notification_text(notification))
    context = ssl.create_default_context()
    client = (
        smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
        if port == 465 else smtplib.SMTP(host, port, timeout=TIMEOUT)
    )
    with client:
        if port != 465:
            client.starttls(context=context)
        client.login(user, os.environ["SMTP_PASS"])
        if client.send_message(message, to_addrs=recipients):
            raise smtplib.SMTPException("部分收件人未接收邮件")


def error_label(error):
    # HTTP and SMTP exceptions can contain destinations or authentication data.
    return f"HTTP {error.code}" if hasattr(error, "code") else type(error).__name__


def main():
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    sources = {"codex_resets": codex_resets, "antigravity_resets": antigravity_resets}
    if os.getenv("NOTIFY_CODEX_SIGNAL", "true").lower() == "true":
        sources["codex_signals"] = codex_signals
    channels = {}
    if all(os.getenv(name) for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")):
        channels["Telegram"] = send_telegram
    if all(os.getenv(name) for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS")):
        channels["Email"] = send_email

    pending = state.setdefault("pending", {})
    failed = False
    for source, check in sources.items():
        try:
            events = check()
        except Exception as error:
            print(f"::error::{source} 检查失败（{error_label(error)}）", flush=True)
            failed = True
            continue

        first_check = source not in state
        seen = state.setdefault(source, [])
        for item in events:
            if item["id"] not in seen:
                seen.append(item["id"])
                if not first_check:
                    pending[f"{source}:{item['id']}"] = {"event": item, "delivered": []}
        print(f"{source}: {'已初始化' if first_check else '检查成功'}，共 {len(events)} 条记录")

    if not channels:
        print("尚未配置完整的通知渠道，新公告会等待配置完成后发送。")

    for key, item in list(pending.items()):
        if not channels:
            break
        for name, send in channels.items():
            if name in item["delivered"]:
                continue
            try:
                send(item["event"])
            except Exception as error:
                print(f"::error::{name} 发送失败（{error_label(error)}）", flush=True)
                failed = True
            else:
                item["delivered"].append(name)
                print(f"{name}: 已发送 {key}")
        if all(name in item["delivered"] for name in channels):
            del pending[key]

    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if os.getenv("TEST_NOTIFY", "false").lower() == "true":
        if not channels:
            print("::error::请先配置至少一个完整的通知渠道。")
            return 1
        test = {
            "title": "🔔 重置监控测试通知",
            "body": "这是 GitHub Actions 发出的测试消息。\n\nData: codex-reset.com — https://codex-reset.com/\n"
                    "Data: antigravityreset.com — https://antigravityreset.com/",
        }
        for name, send in channels.items():
            try:
                send(test)
            except Exception as error:
                print(f"::error::{name} 测试发送失败（{error_label(error)}）")
                failed = True
            else:
                print(f"{name}: 测试消息已发送")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
