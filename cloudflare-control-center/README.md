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

Open the Worker `workers.dev` URL. The dashboard prompts for `PANEL_PASSWORD`; the password is held in browser session storage only. The engine is disabled by default.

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
