import json
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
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


def event(event_id, title, lines, link, source):
    if not PUBLIC_LINK.fullmatch(link or ""):
        link = source
    credit = f"Data: {source.removeprefix('https://').rstrip('/')} — {source}"
    return {"id": str(event_id), "title": title, "body": "\n".join([*lines, link, "", credit])}


def codex_resets():
    timeline = json.loads(fetch(CODEX + "api/timeline?group=reset&limit=50"))
    items = sorted(timeline["events"], key=lambda item: item.get("announced_at") or "")
    return [
        event(
            item["id"], "✅ Codex 额度重置公告",
            [f"公告时间：{beijing_time(item.get('announced_at'))}", item.get("summary") or "已发布重置公告"],
            item.get("url"), CODEX,
        )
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
    probabilities = forecast.get("probabilities") or {}
    lines = [signal.get("summary") or "追踪站记录到重置预告"]
    if window.get("target_at"):
        label = "预告截止" if window.get("target_kind") == "deadline" else "预告时间"
        lines.append(f"{label}：{beijing_time(window['target_at'])}")
    if all(probabilities.get(f"rounded_{hours}h") is not None for hours in (24, 48)):
        lines.append(f"追踪站模型 24h / 48h：{probabilities['rounded_24h']}% / {probabilities['rounded_48h']}%")
    return [event(signal_id, "⚠️ Codex 重置预警", lines, signal.get("url"), CODEX)]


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
        posts[post_id] = event(
            post_id, "🚀 Antigravity 公开额度重置公告",
            [f"公告时间：{beijing_time(posted_at.isoformat())}", summary[:800]],
            f"https://x.com/_mohansolo/status/{post_id}", ANTIGRAVITY,
        )
    if not posts:
        raise ValueError("Antigravity 首页未找到正式公告链接")
    return [posts[post_id] for post_id in sorted(posts, key=int)]


def send_telegram(notification):
    result = json.loads(fetch(
        f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
        {"chat_id": os.environ["TELEGRAM_CHAT_ID"],
         "text": notification["title"] + "\n\n" + notification["body"]},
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
    message.set_content(notification["body"])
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
