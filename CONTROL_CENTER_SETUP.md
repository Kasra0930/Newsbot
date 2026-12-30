# GitHub Pages Control Center

This branch adds a static Persian dashboard for the existing Newsbot GitHub Actions workflow.

## Architecture

- GitHub Pages hosts the static dashboard from `docs/`.
- The dashboard calls the GitHub REST API directly from the browser.
- A fine-grained personal access token is entered by the owner and held in `sessionStorage` only.
- GitHub Actions continues to run `bot.py`; the Python news engine and Telegram secrets are not moved into the browser.
- The repository variable `NEWSBOT_ENABLED` controls scheduled runs. Missing or any value other than `false` means enabled. Manual dispatch remains available when the schedule is off.

## Required token

Create a fine-grained personal access token restricted to this repository only:

- Actions: Read and write
- Variables: Read and write
- Contents: Read-only
- Metadata: Read-only (automatically selected)

Do not commit the token, put it in HTML, or share it in chat. The dashboard stores it only for the current browser session. Revoke it from GitHub settings when no longer needed.

## Enable GitHub Pages

This is a one-time repository setting that the workflow cannot enable using the automatically provided `GITHUB_TOKEN`:

1. Open **Settings → Pages** in the repository.
2. Under **Build and deployment → Source**, select **GitHub Actions**.
3. Save the setting, then open **Actions → Deploy Newsbot Control Center → Run workflow** (or push an update under `docs/`).

The deployment workflow first checks the dashboard JavaScript and the Python bot syntax, then publishes only the `docs/` directory. It does not include Telegram secrets.

Expected URL after deployment:

`https://kasra0930.github.io/Newsbot/`

## Telegram secrets

The existing workflow still uses the repository Actions secrets:

- `BOT_TOKEN` or `TELEGRAM_BOT_TOKEN`
- `CHANNEL_ID` or `DESTINATION_CHANNEL`

No secret values are needed by the dashboard. The dashboard cannot read or display repository secrets.

## Safe rollout

Keep the Cloudflare Worker publisher disabled. Do not enable a second publishing engine while the existing GitHub Actions workflow is active. Use the dashboard's **اجرای دستی Newsbot** button for a controlled test, then inspect the workflow log before changing production scheduling.
