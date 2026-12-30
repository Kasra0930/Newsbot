# Newsbot Control Center

A Cloudflare Worker dashboard and scheduled news publishing engine for the existing Newsbot project.

## Features
- Mobile-friendly Persian control panel
- Enable/disable automatic publishing
- Adjustable run interval (5–60 minutes), max posts per run, and article age
- RSS and public Telegram sources, with add/disable/delete controls
- URL and fuzzy-title deduplication
- Telegram publishing and optional pinning
- D1-backed settings, publication history, and execution logs
- Read-only Cloudflare inventory (Workers and D1 databases) in the central dashboard
- Cron checks every five minutes; the panel controls the effective interval

## Setup
1. Create a D1 database named `newsbot-control-db`.
2. Replace `REPLACE_WITH_D1_DATABASE_ID` in `wrangler.jsonc`.
3. Configure Worker secrets (never commit these values):
   - `PANEL_PASSWORD`: unique random password, at least 20 characters.
   - `TELEGRAM_BOT_TOKEN`: Telegram bot token.
   - `CHANNEL_ID`: destination channel ID (for example `@your_channel`).
4. Apply schema: `npx wrangler d1 execute newsbot-control-db --remote --file=schema.sql`.
5. Deploy: `npx wrangler deploy`.

Open the Worker `workers.dev` URL. The dashboard prompts for `PANEL_PASSWORD`; the password is held in browser session storage only. The engine is disabled by default. A database-independent health endpoint is available at `/healthz`.

## Local development
```bash
npm install --save-dev wrangler
npx wrangler dev
```

## Important
- Independent Cloudflare deployment; the current Python bot and GitHub Actions workflow are not overwritten.
- Public Telegram HTML parsing is best-effort and may need updates if Telegram changes its markup.
- Do not enable this engine and the existing GitHub Actions publisher simultaneously, or duplicate posts may occur.
- Cloudflare Cron Triggers use UTC; the configured interval is elapsed-time based.


## Current Cloudflare resources

A Worker has been deployed to the connected Cloudflare account:
- Worker: `newsbot-control-center`
- D1 database: `newsbot-control-db`
- D1 database ID: `7924fac2-2d90-4714-8c3a-910134865890`
- Cron trigger: `*/5 * * * *`
- Workers.dev subdomain: enabled

Expected dashboard URL:
`https://newsbot-control-center.zeus-zdzbfa.workers.dev`

The Worker is deployed with its required secret bindings. Secret values are never returned by the dashboard. The publishing engine remains disabled by default.

## Add the required secrets in Cloudflare

In **Cloudflare Dashboard → Workers & Pages → newsbot-control-center → Settings → Variables and Secrets**, add these as secrets:

| Name | Value |
|---|---|
| `PANEL_PASSWORD` | A new, unique password with at least 20 characters |
| `TELEGRAM_BOT_TOKEN` | The token from BotFather |
| `CHANNEL_ID` | Destination channel ID or `@channel_username` |
| `CF_API_TOKEN` | Read-only Cloudflare API token with Account Workers Scripts: Read and D1: Read permissions |

Do not put these values in GitHub files or send them in chat. The account ID is configured as a non-secret Worker variable. After saving the secrets, open the dashboard URL and enter the panel password. Use **Run manually** once before enabling automatic publishing.

## Switching from GitHub Actions

The existing Python workflow in `.github/workflows/news.yml` still runs every 10 minutes. Keep the Cloudflare engine disabled while that workflow is active. When you are ready to move publishing to Cloudflare, disable the GitHub Actions schedule (or disable that workflow) first, then enable automatic publishing in this panel. This avoids duplicate Telegram posts.


## Runtime diagnostics

- Open `/healthz` to check that the Worker request handler responds without touching D1 or reading any secrets.
- After signing in to the dashboard, use **بررسی Secretها و سرویس‌ها** to verify the D1 connection, Telegram bot token, destination channel access, and read-only Cloudflare API permissions.
- The diagnostics endpoint reports only pass/fail states. It never returns secret values.
- The public dashboard route no longer runs D1 schema initialization before sending the HTML page. D1 initialization happens only on authenticated API routes.
