"""@technology-style headline image, made on GitHub (the cloud drafting session cannot reach Wikimedia).
meta.json: "headline": {"photo_query": "New Glenn rocket launch", "lines": [[["BLUE ORIGIN JUST RAISED","w"]], [["$10 BILLION","y"],[" AT A","w"]], [["$140B VALUATION","w"]]]}
Finds a free-licence photo on Wikimedia Commons (public domain / CC0 / CC BY / CC BY-SA), crops it to 1200x1350,
adds the black band + white/yellow headline + TECH UPDATE tag + photo credit. Returns (png, credit) or (None, "")."""
import io, json, re, urllib.parse, urllib.request
from PIL import Image, ImageDraw, ImageFont

UA = {"User-Agent": "linkedin-autopost-image/1.0 (GitHub Actions)"}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
OK_LIC = ("public domain", "cc0", "cc by", "cc-by", "pdm")


def _get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40).read()


def find_photo(query):
    q = urllib.parse.urlencode({"action": "query", "generator": "search", "gsrsearch": query + " filetype:bitmap",
                                "gsrnamespace": 6, "gsrlimit": 20, "prop": "imageinfo",
                                "iiprop": "url|size|extmetadata|mime", "iiurlwidth": 1920, "format": "json"})
    pages = json.loads(_get("https://commons.wikimedia.org/w/api.php?" + q)).get("query", {}).get("pages", {})
    for p in sorted(pages.values(), key=lambda p: p.get("index", 99)):
        ii = p["imageinfo"][0]; m = ii.get("extmetadata", {})
        lic = m.get("LicenseShortName", {}).get("value", "")
        cat = (m.get("Categories", {}).get("value", "") + p["title"]).lower()
        if ii.get("mime") not in ("image/jpeg", "image/png") or ii["width"] < 1000 or ii["height"] < 900:
            continue
        if not any(l in lic.lower() for l in OK_LIC) or "ai-generated" in cat or "ai generated" in cat:
            continue
        artist = re.sub("<[^>]+>", "", m.get("Artist", {}).get("value", "")).strip()[:60]
        return ii.get("thumburl") or ii["url"], f"Photo: {artist or 'Wikimedia Commons'} ({lic})", ii["descriptionurl"]
    return None, "", ""


def make(meta, out):
    h = meta.get("headline") or {}
    url, credit, page = find_photo(h.get("photo_query", "")) if h.get("photo_query") else (None, "", "")
    W, H = 1200, 1350
    if url:
        im = Image.open(io.BytesIO(_get(url))).convert("RGB")
        s = max(W / im.width, H / im.height)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
        x = (im.width - W) // 2; y = int((im.height - H) * 0.4)
        im = im.crop((x, y, x + W, y + H))
    else:
        im = Image.new("RGB", (W, H), (18, 18, 22))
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
