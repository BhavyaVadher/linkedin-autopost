# LinkedIn autopost (free, approval-first)

Every morning a Claude cloud routine checks the last 48 hours of AI news (a big new launch takes the day), writes a LinkedIn post and a real-looking image, and commits them to `drafts/YYYY-MM-DD/`.
GitHub Actions render the image and open an **issue** — you get it as a notification in the GitHub mobile app.

- Comment **approve** → it posts to LinkedIn (text + image) and replies with the link.
- Comment **skip** → closed, nothing posted.
- Want different wording? Edit the text between the lines in the issue first, then comment **approve**.

Each draft is also sent to **Telegram** with ✅ Approve / ❌ Skip buttons (secret `TELEGRAM_JSON`; taps are handled within seconds by `telegram-listen.yml`, which long-polls while a draft is open; only taps from that chat count).

Only the repo owner's comments can publish. Everything here runs on free tiers.

## Files

| Path | What it is |
|---|---|
| `drafts/<date>/post.txt` | Post text (written by the routine) |
| `drafts/<date>/card.png` | The image. Made one of three ways: `card.html` rendered by the Action (realistic code screenshot from `templates/code-window.html`), a real Chrome screenshot of `screenshot_url` from meta.json (top area, cookie pop-ups cropped out), or a real chart / licensed Wikimedia photo the routine saves itself. No image = text-only post. |
| `drafts/<date>/meta.json` | Topic, alt hook, first comment, sources |
| `templates/code-window.html` | Realistic editor + terminal screenshot (real code, real output) |
| `templates/card-template.html` | Old meme-card template (retired 2026-12-02: looked AI-made) |
| `scripts/linkedin.py` | LinkedIn API client (stdlib only) |
| `scripts/drafts.py` | Action logic: open issues, approve/skip, token check |
| `posts-log.md` | History of posted/skipped drafts |

## One-time LinkedIn setup (≈15 min)

1. Go to <https://www.linkedin.com/developers/apps> → **Create app**.
   - App name: anything (e.g. "Bhavya autopost").
   - LinkedIn Page: LinkedIn requires one. Pick any page you admin, or create a free page first (Me → *Post a job / Create a Company Page*) — it can be a simple personal-brand page.
   - Upload any logo, accept the terms, **Create app**.
2. In the app, open **Products** and request both (instant, free):
   - **Share on LinkedIn**
   - **Sign In with LinkedIn using OpenID Connect**
3. Open **Docs and tools → OAuth Token Tools** (or <https://www.linkedin.com/developers/tools/oauth/token-generator>):
   - Select your app, tick scopes **openid**, **profile**, **w_member_social**, click **Request access token**, sign in and allow.
   - Copy the **access token** (valid 60 days).
4. In this GitHub repo: **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `LINKEDIN_TOKEN` · Value: the token.

## Refresh the token (every ~60 days)

A weekly Action checks the token and opens an issue when it stops working. Repeat step 3, then update the `LINKEDIN_TOKEN` secret (step 4).
