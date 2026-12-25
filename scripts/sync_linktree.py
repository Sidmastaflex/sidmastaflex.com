"""Sync Upcoming Events from Linktree -> assets/events.json (+ flyer thumbnails).

Runs in GitHub Actions on a schedule. Only ticketing/RSVP links count as events;
socials, music links, and the site's own link are ignored.
"""
import os, re, json, hashlib, urllib.request
from urllib.parse import parse_qs, urljoin, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVENTS_JSON = os.path.join(ROOT, "assets", "events.json")
FLYER_DIR = os.path.join(ROOT, "assets", "events")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}

EVENT_DOMAINS = (
    "posh.vip", "eventbrite.", "partiful.com", "ticketfairy.com", "dice.fm",
    "ra.co", "residentadvisor.", "shotgun.live", "tixr.com", "seetickets.",
    "ticketweb.", "universe.com", "withfriends.co", "eventsta.com", "eventvesta.com",
    "tickettailor.com", "lu.ma", "ticketleap.", "ticketspice.", "eventeny.com", "allevents.in",
    "pear.us", "ticketmaster.", "axs.com", "etix.com", "showclix.com", "holdmyticket.com",
)

COUNTRY_TLD = r"(com|net|org|[a-z]{2}|com?\.[a-z]{2})$"
MAX_BYTES = 15 * 1024 * 1024  # largest page or flyer we will download
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8")

def is_event_url(url):
    """True for an https link whose host really is a known ticketing site.

    Checks the host, not the whole address, so https://evil.com/?x=dice.fm
    does not pass. Entries ending in "." match any country version, such as
    eventbrite.com or eventbrite.co.uk, but not eventbrite.evil.com.
    """
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        return False
    for d in EVENT_DOMAINS:
        if d.endswith("."):
            if re.search(r"(^|\.)" + re.escape(d) + COUNTRY_TLD, host):
                return True
        elif host == d or host.endswith("." + d):
            return True
    return False

def is_image(data):
    return data.startswith(IMAGE_MAGIC) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")

def fetch(url):
    if urlparse(url).scheme != "https":
        raise ValueError("refusing non-https address")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as res:
        data = res.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("download too large")
    return data

def find_links(data):
    """Return the list of link dicts from Linktree's __NEXT_DATA__.

    Linktree moved links from pageProps.account.links to pageProps.links
    (Nov 2026). Try known paths first, then search the tree for any "links"
    list of dicts with a "url" key so the next reshuffle doesn't break us.
    """
    pp = data.get("props", {}).get("pageProps", {})
    for cand in (pp.get("links"), (pp.get("account") or {}).get("links")):
        if isinstance(cand, list) and cand:
            return cand

    def walk(o):
        if isinstance(o, dict):
            v = o.get("links")
            if isinstance(v, list) and v and isinstance(v[0], dict) and "url" in v[0]:
                return v
            for x in o.values():
                r = walk(x)
                if r:
                    return r
        elif isinstance(o, list):
            for x in o:
                r = walk(x)
                if r:
                    return r
        return None

    found = walk(data)
    if not found:
        raise SystemExit(f"Linktree page structure changed: no links list (pageProps keys: {sorted(pp)[:40]})")
    return found

def main():
    html = fetch("https://linktr.ee/sidmastaflex").decode("utf-8", "ignore")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise SystemExit("Linktree page structure changed: no __NEXT_DATA__")
    links = find_links(json.loads(m.group(1)))
    print(f"Found {len(links)} Linktree link(s)")

    events = []
    for l in links:
        url = (l.get("url") or "").strip()
        if not is_event_url(url):
            continue
        eid = hashlib.sha1(url.encode()).hexdigest()[:12]
        ev = {"id": eid, "title": (l.get("title") or "").strip(), "url": url, "image": ""}
        img_path = os.path.join(FLYER_DIR, eid + ".jpg")
        if os.path.exists(img_path):
            ev["image"] = f"assets/events/{eid}.jpg"
        else:
            try:
                page = fetch(url).decode("utf-8", "ignore")
                im = (re.search(r'property="og:image"\s+content="([^"]+)"', page)
                      or re.search(r'content="([^"]+)"\s+property="og:image"', page)
                      or re.search(r'name="twitter:image"\s+content="([^"]+)"', page))
                if im:
                    img_url = im.group(1).replace("&amp;", "&")
                    if "_next/image" in img_url:  # eventbrite proxy
                        img_url = parse_qs(urlparse(img_url).query).get("url", [img_url])[0]
                    if img_url.startswith("/"):
                        img_url = urljoin(url, img_url)
                    data = fetch(img_url)
                    if len(data) > 5000 and is_image(data):
                        os.makedirs(FLYER_DIR, exist_ok=True)
                        with open(img_path, "wb") as f:
                            f.write(data)
                        ev["image"] = f"assets/events/{eid}.jpg"
                ot = re.search(r'property="og:title"\s+content="([^"]+)"', page)
                if ot and not ev["title"]:
                    ev["title"] = ot.group(1)
            except Exception:
                pass
        events.append(ev)

    old = ""
    if os.path.exists(EVENTS_JSON):
        with open(EVENTS_JSON, encoding="utf-8") as f:
            old = f.read()
    new = json.dumps({"events": events}, indent=1)
    if new != old:
        with open(EVENTS_JSON, "w", encoding="utf-8") as f:
            f.write(new)
        print(f"CHANGED: {len(events)} event(s)")
    else:
        print(f"UNCHANGED: {len(events)} event(s)")

if __name__ == "__main__":
    main()
