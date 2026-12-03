import json
import os
import unittest
from unittest.mock import patch

from scripts import check_resets as m

POST = "https://x.com/thsottiaux/status/2127987172976529572"
PUBLISHED = "2026-12-03T07:27:00Z"


class FormatTests(unittest.TestCase):
    def test_codex_mixed_announcement(self):
        summary = ("Took a while longer to propagate, but all done. Tomorrow, we reset again. "
                   "Will just say that it will by by EOD and not a specific time. https://t.")
        n = m.reset_notice("42", "Codex", summary, POST, m.CODEX, published=PUBLISHED)
        self.assertEqual(n["title"], "Codex · 重置预告")
        rendered = m.notification_text(n, html=True)
        self.assertIn("<b>下一轮：发帖次日结束前</b>", rendered)
        self.assertIn("原帖未明确时区", rendered)
        self.assertIn("上一轮：发帖者称已完成", rendered)
        self.assertIn("发布：2026-12-03 15:27 北京时间", rendered)
        self.assertNotIn("Took a while", rendered)
        self.assertNotIn("https://t.", rendered)
        self.assertEqual(rendered.count(POST), 1)

    def test_completion_and_unknown_separated(self):
        completed = m.reset_notice(1, "Codex", "The reset is complete.", POST, m.CODEX)
        self.assertEqual(completed["title"], "Codex · 重置已完成")
        unknown = m.reset_notice(2, "Antigravity", "We are investigating quota reset issues.", None, m.ANTIGRAVITY)
        self.assertEqual(unknown["title"], "Antigravity · 新公告")
        self.assertIn("重置时间：未提取", m.notification_text(unknown))
        self.assertNotIn("查看原帖", m.notification_text(unknown, html=True))

    def test_negations_do_not_claim_completion(self):
        n = m.reset_notice(3, "Codex", "The reset is not yet done. We won't reset tomorrow.", POST, m.CODEX)
        self.assertEqual(n["title"], "Codex · 新公告")

    def test_forecast_uses_structured_deadline_and_labels_model(self):
        signal = {"official_signal": {"alert_event_id": 6, "url": POST,
                                     "window": {"target_at":"2026-12-04T01:00:00Z","target_kind":"deadline"}},
                  "probabilities": {"rounded_24h": 75, "rounded_48h": 80}}
        with patch.object(m, "fetch", return_value=json.dumps(signal)):
            n, = m.codex_signals()
        self.assertEqual(n["id"], "6")
        self.assertEqual(n["time"], "2026-12-04 09:00 北京时间")
        self.assertIn("预告截止", m.notification_text(n))
        self.assertIn("追踪站预测：24 小时 75% · 48 小时 80%", m.notification_text(n))

    def test_existing_queue_and_html_escape(self):
        old = {"title":"旧 & <test>", "body":"原文 <a> & 2"}
        self.assertEqual(m.notification_text(old), old["body"])
        self.assertIn("&lt;a&gt; &amp;", m.notification_text(old, html=True))
        n = m.reset_notice(1, "A & B", "<b>not trusted</b>", "https://wrong.invalid/", m.CODEX)
        self.assertIn("A &amp; B", m.notification_text(n, html=True))
        self.assertNotIn("wrong.invalid", m.notification_text(n, html=True))

    def test_telegram_payload_is_html_without_previews(self):
        n = m.reset_notice(1, "Codex", "Tomorrow, we reset.", POST, m.CODEX, published=PUBLISHED)
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token", "TELEGRAM_CHAT_ID": "42"}), \
             patch.object(m, "fetch", return_value=b'{"ok":true}') as mocked:
            m.send_telegram(n)
        _, payload = mocked.call_args.args
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertEqual(payload["link_preview_options"], {"is_disabled": True})
        self.assertIn("<b>Codex · 重置预告</b>", payload["text"])

    def test_antigravity_source_still_uses_the_original_status_id(self):
        url = "https://x.com/_mohansolo/status/2127987172976529572"
        body = f'<article>Antigravity quota reset is complete. <a href="{url}">View Post</a></article>'
        with patch.object(m, "fetch", return_value=body):
            n, = m.antigravity_resets()
        self.assertEqual(n["id"], "2127987172976529572")
        self.assertEqual(n["post"], url)
        self.assertEqual(n["title"], "Antigravity · 重置已完成")


if __name__ == "__main__":
    unittest.main()
