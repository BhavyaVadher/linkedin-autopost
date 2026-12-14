"""GitHub Action helpers: turn new drafts into issues, and publish/skip on comment.

Usage (from workflows):
  python scripts/drafts.py open-issues     # after a push: render + open an issue per new draft
  python scripts/drafts.py handle-comment  # on issue_comment: approve / skip
  python scripts/drafts.py check-token     # weekly: warn if the LinkedIn token stopped working
  python scripts/drafts.py tg-poll         # every 5 min: Approve / Skip buttons tapped in Telegram

Telegram (optional): secret TELEGRAM_JSON = {"bot_token": "...", "chat_id": "..."}. Each new draft is also sent
to Telegram with Approve / Skip buttons; only taps from that chat count.
"""
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import linkedin  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = os.environ.get("GITHUB_REPOSITORY", "")
REF = os.environ.get("GITHUB_REF_NAME", "main")
LISTENER = False   # True inside tg-listen (the Telegram button listener)
START, END = "<!-- POST:START -->", "<!-- POST:END -->"


def sh(*args, check=True, capture=False):
    r = subprocess.run(args, check=check, text=True, capture_output=capture)
    return r.stdout if capture else None


def gh_json(*args):
    return json.loads(sh("gh", *args, capture=True) or "null")


def tg_conf():
    raw = os.environ.get("TELEGRAM_JSON", "").strip()
    return json.loads(raw) if raw else None


def tg(method, params=None, files=None):
    c = tg_conf()
    if not c:
        return None
    url = f"https://api.telegram.org/bot{c['bot_token']}/{method}"
    params = dict(params or {})
    if files:  # multipart upload (stdlib only)
        b = uuid.uuid4().hex
        parts = []
        for k, v in params.items():
            parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
        for k, (name, data) in files.items():
            parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{name}\"\r\n"
                         f"Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
        body = b"".join(parts) + f"--{b}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except Exception as e:  # never break the GitHub flow because of Telegram
        print("telegram error:", e)
        return None


def tg_send_draft(num, text, png, issue_url):
    c = tg_conf()
    if not c:
        return
    kb = json.dumps({"inline_keyboard": [[{"text": "✅ Approve & post", "callback_data": f"li:approve:{num}"},
                                          {"text": "❌ Skip", "callback_data": f"li:skip:{num}"}]]})
    msg = f"LinkedIn draft:\n\n{text}"
    if png and png.exists():
        tg("sendPhoto", {"chat_id": c["chat_id"]},
           files={"photo": ("card.png", png.read_bytes())})
    tg("sendMessage", {"chat_id": c["chat_id"], "text": msg[:4000], "reply_markup": kb,
                       "disable_web_page_preview": "true"})


def tg_note(text):
    c = tg_conf()
    if c:
        tg("sendMessage", {"chat_id": c["chat_id"], "text": text})


def ensure_label(name, color, desc):
    sh("gh", "label", "create", name, "--color", color, "--description", desc, "--force", check=False)


def _chrome():
    return next(p for p in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
                if subprocess.run(["which", p], capture_output=True).returncode == 0)


def render(card_html: pathlib.Path, size=(1080, 1350)) -> pathlib.Path:
    png = card_html.with_suffix(".png")
    sh(_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
       "--force-device-scale-factor=1", f"--window-size={size[0]},{size[1]}", "--allow-file-access-from-files",
       "--virtual-time-budget=8000", f"--screenshot={png}", f"file://{card_html}")
    return png


def screenshot_url(url: str, png: pathlib.Path, size=(1200, 1350)) -> pathlib.Path:
    """Real screenshot of a public page (e.g. the official announcement), at 2x for a crisp image."""
    sh(_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
       "--force-device-scale-factor=2", f"--window-size={size[0]},{size[1]}", "--virtual-time-budget=15000",
       "--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
       f"--screenshot={png}", url, check=False)
    return png


def crop(png: pathlib.Path, box):
    """Keep only box = [x, y, w, h] (CSS px; the screenshot is 2x) - e.g. the headline area, leaving cookie pop-ups out."""
    try:
        from PIL import Image
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pillow"], check=False)
        from PIL import Image
    x, y, w, h = (int(v) * 2 for v in box)
    im = Image.open(png); im.crop((x, y, min(x + w, im.width), min(y + h, im.height))).save(png)
    return png


def make_image(d: pathlib.Path, meta: dict):
    """Image for a draft, first match wins:
    card.html (rendered; meta "image_size": [w, h], default 1080x1350) -> meta "screenshot_url" (real page screenshot)
    -> a card.png the routine made itself (real chart / licensed photo). No image -> text-only post."""
    size = tuple(meta.get("image_size") or (1080, 1350))
    if meta.get("headline") and not (d / "card.png").exists():
        try:
            import headline
            png, credit = headline.make(meta, d / "card.png")
            if credit:
                meta.setdefault("sources", []).append(credit)
                meta["first_comment"] = ((meta.get("first_comment") or "") + " " + credit).strip()
                (d / "meta.json").write_text(json.dumps(meta, indent=2))
            return png
        except Exception as e:
            print("headline image failed:", e)
    if (d / "card.html").exists():
        return render(d / "card.html", size)
    if meta.get("screenshot_url"):
        png = screenshot_url(meta["screenshot_url"], d / "card.png", tuple(meta.get("image_size") or (1200, 1350)))
        if not png.exists():
            return None
        return crop(png, meta.get("screenshot_crop") or [0, 0, 1200, 1000])
    return d / "card.png" if (d / "card.png").exists() else None


def read_meta(d: pathlib.Path) -> dict:
    p = d / "meta.json"
    return json.loads(p.read_text()) if p.exists() else {}


def open_one(d: pathlib.Path, listen=True):
    """Render the image, open the approval issue and send the draft to Telegram."""
    meta = read_meta(d)
    png = make_image(d, meta)
    text = (d / "post.txt").read_text().strip()
    img_md = ""
    if png and png.exists():
        rel = png.relative_to(ROOT).as_posix()
        img_md = f"![post image](https://github.com/{REPO}/blob/{REF}/{rel}?raw=true)\n\n"
    sources = "\n".join(f"- {s}" for s in meta.get("sources", [])) or "- (none)"
    body = (
        f"<!-- DRAFT:{d.name} REF:{REF} -->\n"
        f"**Topic:** {meta.get('topic', '')}\n\n"
        f"{meta.get('why', '')}\n\n"
        f"{img_md}"
        "Reply **approve** to post it to LinkedIn now, or **skip** to discard. "
        "To change the wording, edit the text between the lines below first, then reply approve.\n\n"
        f"{START}\n```text\n{text}\n```\n{END}\n\n"
        f"**Alternative hook:** {meta.get('alt_hook', '')}\n\n"
        f"**Suggested first comment:** {meta.get('first_comment', '') or '(none)'}\n\n"
        f"**Sources:**\n{sources}\n"
    )
    title = f"LinkedIn draft {d.name}: {meta.get('hook', text.splitlines()[0])[:80]}"
    url = sh("gh", "issue", "create", "--title", title, "--body", body, "--label", "draft",
             "--assignee", REPO.split("/")[0], capture=True).strip()
    (d / "issue.txt").write_text(url + "\n")
    tg_send_draft(url.rstrip("/").split("/")[-1], text, png, url)
    if listen:   # never from inside the listener: a new listener run would cancel the current one
        sh("gh", "workflow", "run", "telegram-listen.yml", check=False)   # start listening for the Approve / Skip tap
    print("Opened", url)


def commit_drafts(msg):
    sh("git", "config", "user.name", "github-actions[bot]")
    sh("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    sh("git", "add", "drafts")
    sh("git", "commit", "-m", msg)
    sh("git", "pull", "--rebase", "--quiet")
    sh("git", "push")


def open_issues():
    """Open the day's main draft. Backup drafts (meta "backup": true, folders DATE-b, DATE-c) wait for a Skip."""
    ensure_label("draft", "a78bfa", "LinkedIn draft waiting for approval")
    changed = False
    for post in sorted(ROOT.glob("drafts/*/post.txt")):
        d = post.parent
        if (d / "issue.txt").exists() or read_meta(d).get("backup"):
            continue
        open_one(d)
        changed = True
    if changed:
        commit_drafts("Render draft image(s) and open approval issue(s)")


def next_backup(draft):
    """After a Skip: the next unused backup draft of the same day (DATE-b, then DATE-c, ...)."""
    sh("git", "pull", "--rebase", "--quiet", check=False)
    day = draft[:10]
    for d in sorted(ROOT.glob(f"drafts/{day}-*/")):
        if (d / "post.txt").exists() and not (d / "issue.txt").exists() and d.name != draft:
            return d
    return None


def extract_post(body: str) -> str:
    block = body.split(START, 1)[1].split(END, 1)[0]
    m = re.search(r"```(?:text)?\n(.*?)\n```", block, re.S)
    return (m.group(1) if m else block).strip()


def comment(issue, msg):
    sh("gh", "issue", "comment", str(issue), "--body", msg)


def log_line(draft, status, url=""):
    log = ROOT / "posts-log.md"
    if not log.exists():
        log.write_text("| Date | Status | Link |\n|---|---|---|\n")
    with log.open("a") as f:
        f.write(f"| {draft} | {status} | {url} |\n")
    sh("git", "config", "user.name", "github-actions[bot]")
    sh("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    sh("git", "add", "posts-log.md")
    sh("git", "commit", "-m", f"Log {draft}: {status}")
    sh("git", "pull", "--rebase", "--quiet")
    sh("git", "push")


def handle_comment():
    event = json.loads(pathlib.Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    act(event["issue"], event["comment"]["body"])


def act(issue, words):
    """Approve or skip one draft issue. Returns a short result line (also used for Telegram)."""
    words = words.strip().lower()
    num = issue["number"]
    m = re.search(r"<!-- DRAFT:(\S+) REF:(\S+) -->", issue["body"] or "")
    if not m:
        return "not a draft issue"
    draft, ref = m.group(1), m.group(2)
    if words.startswith("skip"):
        comment(num, "Skipped — nothing was posted.")
        sh("gh", "issue", "close", str(num), "--reason", "not planned")
        log_line(draft, "skipped")
        nxt = next_backup(draft)
        if not nxt:
            return "LinkedIn post skipped - no more drafts today"
        ensure_label("draft", "a78bfa", "LinkedIn draft waiting for approval")
        open_one(nxt, listen=not LISTENER)
        commit_drafts(f"Skip {draft}: open backup draft {nxt.name}")
        return "LinkedIn post skipped - new draft sent"
    if not words.startswith(("approve", "post", "yes")):
        return "ignored"
    token = os.environ.get("LINKEDIN_TOKEN", "").strip()
    if not token:
        comment(num, "Can't post: the `LINKEDIN_TOKEN` secret isn't set. Add it under Settings → Secrets and variables → Actions, then reply **approve** again.")
        return "Can't post: the LINKEDIN_TOKEN secret isn't set."
    sh("git", "fetch", "origin", ref, "--quiet", check=False)
    sh("git", "checkout", f"origin/{ref}", "--", f"drafts/{draft}", check=False)
    text = extract_post(issue["body"])
    png = ROOT / "drafts" / draft / "card.png"
    meta = read_meta(ROOT / "drafts" / draft)
    try:
        if png.exists():
            post_urn, url = linkedin.post_with_image(token, text, png.read_bytes(), meta.get("alt_text", meta.get("hook", "")))
        else:
            post_urn, url = linkedin.post_text(token, text)
    except linkedin.LinkedInError as e:
        hint = ""
        if e.status in (401, 403):
            hint = "\n\nYour LinkedIn token has probably expired (they last 60 days). Make a new one (see README → Refresh the token), update the `LINKEDIN_TOKEN` secret, then reply **approve** again."
        comment(num, f"Posting failed — nothing was published.\n\n```\n{e}\n```{hint}")
        tg_note(f"[LinkedIn #{num}] Posting FAILED — nothing was published.\n{str(e)[:300]}{hint}")
        raise SystemExit(1)
    first = (meta.get("first_comment") or "").strip()
    note = ""
    if first:
        # LinkedIn's free "Share on LinkedIn" product can't create comments (403), so hand it over to paste.
        note = f"\n\nSuggested first comment (paste it under the post within the first hour):\n\n> {first}"
    comment(num, f"Posted to LinkedIn: {url}{note}")
    sh("gh", "issue", "close", str(num), "--reason", "completed")
    log_line(draft, "posted", url)
    return "LinkedIn post live"


def handle_update(u, c):
    q = u.get("callback_query")
    if not q:
        return
    data = q.get("data", "")
    chat = str(((q.get("message") or {}).get("chat") or {}).get("id", ""))
    if not data.startswith("li:") or chat != str(c["chat_id"]):
        tg("answerCallbackQuery", {"callback_query_id": q["id"]}); return
    _, word, num = data.split(":")
    if word == "test":
        tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Test received"}); return
    tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Working on it..."})
    msg = q.get("message") or {}
    tg("editMessageReplyMarkup", {"chat_id": chat, "message_id": msg.get("message_id"), "reply_markup": json.dumps({"inline_keyboard": []})})
    try:
        issue = gh_json("issue", "view", num, "--json", "number,body,state,labels")
    except Exception:
        issue = None
    if not issue or issue["state"] != "OPEN" or "draft" not in [l["name"] for l in issue["labels"]]:
        tg_note("Already done"); return
    try:
        result = act(issue, word)
    except SystemExit:
        return
    tg_note(result)


def open_drafts():
    try:
        return gh_json("issue", "list", "--label", "draft", "--state", "open", "--json", "number") or []
    except Exception:
        return [1]   # unknown: keep listening


def tg_poll():
    """One quick pass (manual use)."""
    c = tg_conf()
    if not c:
        print("no TELEGRAM_JSON"); return
    res = tg("getUpdates", {"timeout": 0, "allowed_updates": json.dumps(["callback_query"])}) or {}
    ups = res.get("result", [])
    for u in ups:
        handle_update(u, c)
    if ups:
        tg("getUpdates", {"offset": ups[-1]["update_id"] + 1, "timeout": 0})
    print(len(ups), "taps")


def tg_listen():
    """Long-poll Telegram for Approve / Skip taps for up to ~5h40m while a draft is open, then hand over to a fresh run.
    Answers a tap within seconds. Public repo, so Actions minutes are free."""
    import time
    global LISTENER
    LISTENER = True
    c = tg_conf()
    if not c:
        print("no TELEGRAM_JSON"); return
    end, offset, checked = time.time() + 5 * 3600 + 40 * 60, None, 0
    while time.time() < end:
        if time.time() - checked > 600:
            checked = time.time()
            if not open_drafts():
                print("no open drafts - stopping"); return
        params = {"timeout": 50, "allowed_updates": json.dumps(["callback_query"])}
        if offset: params["offset"] = offset
        res = tg("getUpdates", params) or {}
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            handle_update(u, c)
        if offset:
            tg("getUpdates", {"offset": offset, "timeout": 0})
    if open_drafts():
        sh("gh", "workflow", "run", "telegram-listen.yml", check=False)
        print("handed over to a new listener run")


def check_token():
    token = os.environ.get("LINKEDIN_TOKEN", "").strip()
    ok = False
    if token:
        try:
            linkedin.whoami(token)
            ok = True
        except linkedin.LinkedInError:
            ok = False
    if ok:
        print("LinkedIn token OK")
        return
    ensure_label("token", "f472b6", "LinkedIn token needs refreshing")
    existing = gh_json("issue", "list", "--label", "token", "--state", "open", "--json", "number")
    if not existing:
        sh("gh", "issue", "create", "--label", "token", "--assignee", REPO.split("/")[0],
           "--title", "LinkedIn token expired — refresh it to keep auto-posting",
           "--body", "The `LINKEDIN_TOKEN` secret no longer works (tokens last 60 days). "
                     "Follow README → Refresh the token, update the secret, then close this issue.")


if __name__ == "__main__":
    {"open-issues": open_issues, "handle-comment": handle_comment, "check-token": check_token, "tg-poll": tg_poll, "tg-listen": tg_listen}[sys.argv[1]]()
