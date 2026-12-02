"""Minimal LinkedIn client: post text + one image as the token's owner.

Needs a member access token with the scopes: openid, profile, w_member_social
(LinkedIn developer app with the "Share on LinkedIn" and
"Sign In with LinkedIn using OpenID Connect" products).
Standard library only, so the GitHub Action needs no pip install.
"""
import datetime as _dt
import json
import re
import urllib.error
import urllib.request

API = "https://api.linkedin.com"


class LinkedInError(RuntimeError):
    def __init__(self, status, body):
        super().__init__(f"LinkedIn API {status}: {body[:500]}")
        self.status = status
        self.body = body


def _request(method, url, token, *, data=None, headers=None, raw=False):
    hdrs = {"Authorization": f"Bearer {token}"}
    if headers:
        hdrs.update(headers)
    body = None
    if data is not None:
        if raw:
            body = data
        else:
            body = json.dumps(data).encode()
            hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode() or "{}"
            return resp.status, dict(resp.headers), (json.loads(text) if text.strip().startswith(("{", "[")) else {})
    except urllib.error.HTTPError as e:
        raise LinkedInError(e.code, e.read().decode(errors="replace")) from None


def whoami(token):
    """Return the member URN (urn:li:person:...) for this token."""
    _, _, info = _request("GET", f"{API}/v2/userinfo", token)
    return f"urn:li:person:{info['sub']}", info.get("name", "")


def _versions():
    """Candidate LinkedIn-Version headers (YYYYMM), newest first."""
    d = _dt.date.today().replace(day=1)
    out = []
    for _ in range(14):
        out.append(d.strftime("%Y%m"))
        d = (d - _dt.timedelta(days=1)).replace(day=1)
    return out


def _rest(method, path, token, data, version):
    return _request(
        method,
        f"{API}/rest/{path}",
        token,
        data=data,
        headers={"LinkedIn-Version": version, "X-Restli-Protocol-Version": "2.0.0"},
    )


def _pick_version(token, author):
    """Find a LinkedIn-Version the API accepts (they expire after ~1 year)."""
    last = None
    for v in _versions():
        try:
            _, _, res = _rest("POST", "images?action=initializeUpload", token,
                              {"initializeUploadRequest": {"owner": author}}, v)
            return v, res
        except LinkedInError as e:
            last = e
            if e.status in (426,) or "VERSION" in e.body.upper():
                continue
            raise
    raise last


_RESERVED = re.compile(r"([\\|{}@\[\]()<>#*_~])")


def to_little_text(text):
    """Escape LinkedIn 'little text' reserved chars; keep #hashtags as real hashtags."""
    parts = []
    pos = 0
    for m in re.finditer(r"(?<![\w&])#(\w+)", text):
        parts.append(_RESERVED.sub(r"\\\1", text[pos:m.start()]))
        parts.append("{hashtag|\\#|" + m.group(1) + "}")
        pos = m.end()
    parts.append(_RESERVED.sub(r"\\\1", text[pos:]))
    return "".join(parts)


def post_with_image(token, text, image_bytes, alt_text=""):
    author, _ = whoami(token)
    version, init = _pick_version(token, author)
    upload_url = init["value"]["uploadUrl"]
    image_urn = init["value"]["image"]
    _request("PUT", upload_url, token, data=image_bytes, raw=True,
             headers={"Content-Type": "application/octet-stream"})
    body = {
        "author": author,
        "commentary": to_little_text(text),
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "content": {"media": {"id": image_urn, "altText": alt_text[:300]}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    _, headers, _ = _rest("POST", "posts", token, body, version)
    post_urn = headers.get("x-restli-id") or headers.get("X-RestLi-Id") or ""
    url = f"https://www.linkedin.com/feed/update/{post_urn}/" if post_urn else "https://www.linkedin.com/in/me/recent-activity/all/"
    return post_urn, url


def post_text(token, text):
    """Text-only post (no image)."""
    author, _ = whoami(token)
    body = {
        "author": author,
        "commentary": to_little_text(text),
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    last = None
    for v in _versions():
        try:
            _, headers, _ = _rest("POST", "posts", token, body, v)
            break
        except LinkedInError as e:
            last = e
            if e.status == 426 or "VERSION" in e.body.upper():
                continue
            raise
    else:
        raise last
    post_urn = headers.get("x-restli-id") or headers.get("X-RestLi-Id") or ""
    url = f"https://www.linkedin.com/feed/update/{post_urn}/" if post_urn else "https://www.linkedin.com/in/me/recent-activity/all/"
    return post_urn, url


def add_comment(token, post_urn, text):
    author, _ = whoami(token)
    version = _versions()[0]
    for v in _versions():
        try:
            from urllib.parse import quote
            _rest("POST", f"socialActions/{quote(post_urn, safe='')}/comments", token,
                  {"actor": author, "object": post_urn, "message": {"text": text}}, v)
            return
        except LinkedInError as e:
            if e.status == 426 or "VERSION" in e.body.upper():
                continue
            raise
