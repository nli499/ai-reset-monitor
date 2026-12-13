# Cloudflare reset monitor

The separate Worker polls Codex Reset (timeline and current announcement) and Antigravity Reset every five minutes. Codex announcements and independently confirmed global resets are distinct events. Public reports do not prove that an individual account has reset.

- Worker KV binding: `STATE` (use an isolated namespace).
- Cloudflare Email Sending binding: `EMAIL`, restricted to one verified destination and the approved sender.
- Set `EMAIL_FROM` and the private `EMAIL_TO` in the deployment, never in this repository. No SMTP credentials are needed.
- First deploy with `LIVE=no`. The scheduled handler saves only source counts and the last check time. If using the temporary HTTP test endpoints, set a random secret `PROBE_KEY`, require its bearer proof, and disable public endpoints and remove the key after testing.
- Once the recipient verifies delivery and scheduled checks are healthy, set `LIVE=yes` and `CUTOVER_AT` to an ISO 8601 UTC timestamp for the migration. Older notices are not replayed. This cutover keeps GitHub's manual workflow dispatch for fallback and removes automatic schedule/push triggers. Merge only after the Worker has passed scheduled execution and both channels have been verified.
- Check: `node --test cloudflare/worker.test.mjs`.

For Telegram, set the `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` secrets in the Worker. Verify the same intended conversation with the authenticated `/test-telegram` path before enabling `TELEGRAM_LIVE=yes`. Email and Telegram delivery are tracked separately so a failed channel does not replay the other.
