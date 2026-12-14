"""@technology-style headline image, made on GitHub (the cloud drafting session cannot reach photo sites).
meta.json: "headline": {"photo_queries": ["New Glenn rocket launch", "New Glenn rocket", "rocket launch"],
                        "lines": [[["BLUE ORIGIN JUST RAISED","w"]], [["$10 BILLION","y"],[" AT A","w"]], [["$140B VALUATION","w"]]]}
("photo_query": "..." still works.) Searches Openverse, then Wikimedia Commons, for a free-licence photo (CC0 / public
domain / CC BY / CC BY-SA): each query, then shorter versions of it, then generic tech photos - so the photo area is
never empty. Crops to 1200x1350, adds the black band + white/yellow headline + TECH UPDATE tag + photo credit.
Returns (png, credit)."""
import io, json, re, urllib.parse, urllib.request
from PIL import Image, ImageDraw, ImageFont
Image.MAX_IMAGE_PIXELS = 400_000_000

UA = {"User-Agent": "linkedin-autopost-image/1.0 (GitHub Actions)"}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
if not __import__("os").path.exists(FONT):   # local test on a Mac
    FONT = "/Library/Frameworks/Python.framework/Versions/3.12/lib/python3.12/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans-Bold.ttf"
OK_LIC = ("public domain", "cc0", "cc by", "cc-by", "pdm")


def _get(url, tries=3):
    import time
    for i in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40).read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(4 * (i + 1))


GENERIC = ["data center servers", "circuit board macro", "computer chip wafer", "server room", "laptop code screen"]
SKIP_WORDS = ("logo", "diagram", "chart", "poster", "icon", "screenshot", "map of", "ai-generated", "ai generated",
              "midjourney", "stable diffusion", "dall-e")


def openverse(query):
    q = urllib.parse.urlencode({"q": query, "license": "cc0,pdm,by,by-sa", "page_size": 20, "mature": "false"})
    try:
        res = json.loads(_get("https://api.openverse.org/v1/images/?" + q)).get("results", [])
    except Exception as e:
        print("openverse error:", e); return
    for r in res:
        t = (r.get("title") or "").lower() + " " + " ".join(x.get("name", "") for x in r.get("tags") or []).lower()
        if (r.get("width") or 0) < 1000 or (r.get("height") or 0) < 700 or any(w in t for w in SKIP_WORDS):
            continue
        if (r.get("filetype") or "jpg").lower() not in ("jpg", "jpeg", "png"):
            continue
        lic = f"{r['license'].upper()} {r.get('license_version') or ''}".strip()
        lic = {"CC0 1.0": "CC0", "PDM 1.0": "Public domain"}.get(lic, "CC " + lic)
        who = re.sub(r"\s+", " ", r.get("creator") or "").strip()[:60]
        if (r.get("width") or 1) / (r.get("height") or 1) > 2.0:      # panoramas crop to mostly sky
            continue
        yield r["url"], f"Photo: {who or r.get('source', 'Openverse')} ({lic})", r.get("foreign_landing_url") or r["url"]


def queries(h):
    qs = list(h.get("photo_queries") or []) + ([h["photo_query"]] if h.get("photo_query") else [])
    out = []
    for q in qs:                      # "Ray-Ban Meta smart glasses" -> "Meta smart glasses" -> "smart glasses"
        w = q.split()
        out.append(q)
        for i in range(1, len(w) - 1):
            if not w[i][0].isdigit():
                out.append(" ".join(w[i:]))
    seen = set()
    return [q for q in out + GENERIC if q and not (q.lower() in seen or seen.add(q.lower()))]


def candidates(h):
    for q in queries(h):
        for f in (openverse, find_photo):
            try:
                for r in f(q):
                    yield q, r
            except Exception as e:
                print("photo search error:", q, e)


def looks_like_photo(im):
    """Reject charts, slides, scans and logos: they have big flat areas of one colour."""
    sm = im.convert("RGB").resize((120, 120))
    px = list(sm.getdata())
    from collections import Counter
    top = Counter((r // 8, g // 8, b // 8) for r, g, b in px).most_common(1)[0][1] / len(px)
    white = sum(1 for r, g, b in px if r > 235 and g > 235 and b > 235) / len(px)
    return top < 0.25 and white < 0.2


def find_photo(query):
    q = urllib.parse.urlencode({"action": "query", "generator": "search", "gsrsearch": query + " filetype:bitmap",
                                "gsrnamespace": 6, "gsrlimit": 20, "prop": "imageinfo",
                                "iiprop": "url|size|extmetadata|mime", "iiurlwidth": 1920, "format": "json"})
    pages = json.loads(_get("https://commons.wikimedia.org/w/api.php?" + q)).get("query", {}).get("pages", {})
    for p in sorted(pages.values(), key=lambda p: p.get("index", 99)):
        ii = p["imageinfo"][0]; m = ii.get("extmetadata", {})
        if ii["width"] / max(ii["height"], 1) > 2.0 or re.search(r"[\u0400-\u04ff\u3040-\u9fff]", p["title"]):
            continue
        lic = m.get("LicenseShortName", {}).get("value", "")
        cat = (m.get("Categories", {}).get("value", "") + p["title"]).lower()
        if ii.get("mime") not in ("image/jpeg", "image/png") or ii["width"] < 1000 or ii["height"] < 900:
            continue
        if not any(l in lic.lower() for l in OK_LIC) or any(w in cat for w in SKIP_WORDS):
            continue
        artist = re.sub("<[^>]+>", "", m.get("Artist", {}).get("value", "")).strip()[:60]
        yield ii.get("thumburl") or ii["url"], f"Photo: {artist or 'Wikimedia Commons'} ({lic})", ii["descriptionurl"]


def make(meta, out):
    h = meta.get("headline") or {}
    W, H = 1200, 1350
    im, credit, page, tried = None, "", "", 0
    for q, (url, credit, page) in candidates(h):
        tried += 1
        if tried > 40:
            break
        try:
            im = Image.open(io.BytesIO(_get(url))).convert("RGB")
        except Exception as e:
            print("photo download failed:", e); im = None; continue
        if looks_like_photo(im):
            print("photo:", q, "->", page); break
        print("not a photo, skipped:", page); im = None
    if im:
        s = max(W / im.width, H / im.height)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
        x = (im.width - W) // 2; y = int((im.height - H) * 0.4)
        im = im.crop((x, y, x + W, y + H))
    else:
        raise RuntimeError("no photo found - refusing to make an image with an empty area")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    band, g = int(H * 0.36), 160
    for i in range(g):
        d.line([(0, H - band - g + i), (W, H - band - g + i)], fill=(0, 0, 0, int(255 * i / g)))
    d.rectangle([0, H - band, W, H], fill=(0, 0, 0, 255))
    im = Image.alpha_composite(im.convert("RGBA"), ov); d = ImageDraw.Draw(im)
    tag = ImageFont.truetype(FONT, 30)
    d.rounded_rectangle([40, 40, 52 + d.textlength("TECH UPDATE", font=tag) + 20, 96], 12, fill=(255, 212, 0))
    d.text((60, 50), "TECH UPDATE", font=tag, fill="black")
    lines = h.get("lines") or [[[meta.get("hook", "").upper(), "w"]]]
    size = 78
    while size > 40:
        f = ImageFont.truetype(FONT, size)
        if all(sum(d.textlength(t, font=f) for t, _ in ln) <= W - 100 for ln in lines):
            break
        size -= 2
    yy = H - band + 40 + (3 - len(lines)) * 50
    for ln in lines:
        xx = (W - sum(d.textlength(t, font=f) for t, _ in ln)) / 2
        for t, c in ln:
            d.text((xx, yy), t, font=f, fill=(255, 212, 0) if c == "y" else "white"); xx += d.textlength(t, font=f)
        yy += int(size * 1.35)
    if credit:
        d.text((W - 40, H - 28), credit, font=ImageFont.truetype(FONT, 18), fill=(170, 170, 170), anchor="rs")
    im.convert("RGB").save(out, quality=92)
    return out, (credit + " " + page).strip()
