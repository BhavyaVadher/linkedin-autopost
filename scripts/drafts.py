"""GitHub Action helpers: turn new drafts into issues, and publish/skip on comment.

Usage (from workflows):
  python scripts/drafts.py open-issues     # after a push: render + open an issue per new draft
  python scripts/drafts.py handle-comment  # on issue_comment: approve / skip
  python scripts/drafts.py check-token     # weekly: warn if the LinkedIn token stopped working
"""
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import linkedin  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = os.environ.get("GITHUB_REPOSITORY", "")
REF = os.environ.get("GITHUB_REF_NAME", "main")
START, END = "<!-- POST:START -->", "<!-- POST:END -->"


def sh(*args, check=True, capture=False):
    r = subprocess.run(args, check=check, text=True, capture_output=capture)
    return r.stdout if capture else None


def gh_json(*args):
    return json.loads(sh("gh", *args, capture=True) or "null")


def ensure_label(name, color, desc):
    sh("gh", "label", "create", name, "--color", color, "--description", desc, "--force", check=False)


def render(card_html: pathlib.Path) -> pathlib.Path:
    png = card_html.with_suffix(".png")
    chrome = next(p for p in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
                  if subprocess.run(["which", p], capture_output=True).returncode == 0)
    sh(chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
       "--force-device-scale-factor=1", "--window-size=1080,1350", "--allow-file-access-from-files",
       "--virtual-time-budget=8000", f"--screenshot={png}", f"file://{card_html}")
    return png


def read_meta(d: pathlib.Path) -> dict:
    p = d / "meta.json"
    return json.loads(p.read_text()) if p.exists() else {}


def open_issues():
    ensure_label("draft", "a78bfa", "LinkedIn draft waiting for approval")
    changed = False
    for post in sorted(ROOT.glob("drafts/*/post.txt")):
        d = post.parent
        if (d / "issue.txt").exists():
            continue
        card = d / "card.html"
        png = render(card) if card.exists() else None
        meta = read_meta(d)
        text = post.read_text().strip()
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
        changed = True
        print("Opened", url)
    if changed:
        sh("git", "config", "user.name", "github-actions[bot]")
        sh("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        sh("git", "add", "drafts")
        sh("git", "commit", "-m", "Render draft image(s) and open approval issue(s)")
        sh("git", "push")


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
    issue = event["issue"]
    words = event["comment"]["body"].strip().lower()
    num = issue["number"]
    m = re.search(r"<!-- DRAFT:(\S+) REF:(\S+) -->", issue["body"] or "")
    if not m:
        return
    draft, ref = m.group(1), m.group(2)
    if words.startswith("skip"):
        comment(num, "Skipped — nothing was posted.")
        sh("gh", "issue", "close", str(num), "--reason", "not planned")
        log_line(draft, "skipped")
        return
    if not words.startswith(("approve", "post", "yes")):
        return
    token = os.environ.get("LINKEDIN_TOKEN", "").strip()
    if not token:
        comment(num, "Can't post: the `LINKEDIN_TOKEN` secret isn't set. Add it under Settings → Secrets and variables → Actions, then reply **approve** again.")
        return
    sh("git", "fetch", "origin", ref, "--quiet", check=False)
    sh("git", "checkout", f"origin/{ref}", "--", f"drafts/{draft}", check=False)
    text = extract_post(issue["body"])
    png = ROOT / "drafts" / draft / "card.png"
    meta = read_meta(ROOT / "drafts" / draft)
    try:
        post_urn, url = linkedin.post_with_image(token, text, png.read_bytes(), meta.get("alt_text", meta.get("hook", "")))
    except linkedin.LinkedInError as e:
        hint = ""
        if e.status in (401, 403):
            hint = "\n\nYour LinkedIn token has probably expired (they last 60 days). Make a new one (see README → Refresh the token), update the `LINKEDIN_TOKEN` secret, then reply **approve** again."
        comment(num, f"Posting failed — nothing was published.\n\n```\n{e}\n```{hint}")
        raise SystemExit(1)
    first = (meta.get("first_comment") or "").strip()
    note = ""
    if first and post_urn:
        try:
            linkedin.add_comment(token, post_urn, first)
            note = "\nFirst comment added."
        except linkedin.LinkedInError as e:
            note = f"\n(Couldn't add the first comment: {e.status})"
    comment(num, f"Posted to LinkedIn: {url}{note}")
    sh("gh", "issue", "close", str(num), "--reason", "completed")
    log_line(draft, "posted", url)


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
    {"open-issues": open_issues, "handle-comment": handle_comment, "check-token": check_token}[sys.argv[1]]()
