"""Only News builder: fetches news feeds, drops opinion and fluff, groups the same story
across outlets, ranks by how widely it's covered, adds short previews, and writes site/index.html.
Standard library only, so it runs anywhere with Python 3.9+."""
import html, json, re, sys, time, unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
NOW = time.time()

OPINION = re.compile(r"\b(opinion|op-ed|oped|editorial|commentary|analysis|column|perspective|letters? to the editor|live updates|live blog|as it happened)\b", re.I)
OPINION_URL = re.compile(r"/(opinion|opinions|commentisfree|editorials?|op-ed|columns?|columnists?|blogs?|live)/", re.I)
FLUFF = re.compile(r"\b(horoscope|astrology|zodiac|quiz|crossword|wordle|sudoku|recipe|in pictures|photos?:|watch:|video:|podcast|newsletter|best deals|deals of the day|black friday deals|discount code|coupon|best .{1,30} to buy|buying guide|review:|gold (price|rate)|petrol price|weather (today|update)|traffic advisory|hostel|admission|exam (date|result)|results? (declared|out)|admit card|answer key|lottery|wishes|quotes|celebrity|bollywood|box office|ott release|bigg boss|kardashian|royal family|fashion|lifestyle|(sells?|sold|buys?|bought) .{0,25}(flats?|apartments?|bungalow|mansion|house|home)s?)\b|cheapest|places to visit|countries to visit|things to do|travel guide|ways to|tips (for|to)|(?-i:\bLIVE\b)|\blive:|[–-] video$", re.I)
STOP = set(("the a an and or but of to in on at for from by with as is are was were be been has have had it its this that these those "
            "after before over under into about amid against says said say new news more than not no will would can could may might who what why how "
            "when where which their they them he she his her you your we our up out off first last two three one year years day days week "
            "report reports latest live update updates top amid also just now").split())


BOT_UA = "OnlyNewsDigest/1.0 (+https://github.com/duckvader009/only-news)"


def fetch(url, timeout=20):
    host = urlparse(url).hostname or ""
    ua = BOT_UA if host.endswith(("wikipedia.org", "wikimedia.org")) else UA  # Wikimedia asks bots to identify themselves
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/html, */*",
                                               "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        if data[:2] == b"\x1f\x8b":  # some servers gzip even when not asked
            import gzip
            data = gzip.decompress(data)
        return data.decode(r.headers.get_content_charset() or "utf-8", errors="replace")


def strip_html(s):
    if not s:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<!--.*?-->", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def make_summary(desc, title):
    if desc and re.search(r"<a [^>]*href", desc) and "news.google.com" in desc:
        return ""  # Google News descriptions are just link lists
    t = strip_html(desc)
    t = re.sub(r"\s*(Continue reading|Read more|The post .* appeared first on .*)\s*\.{0,3}$", "", t)
    if len(t) < 40 or t == title:
        return ""
    if len(t) > 600:
        t = re.sub(r"\s+\S*$", "", t[:600]) + "…"
    return t


def to_unix(s):
    if not s:
        return 0
    s = s.strip()
    try:
        return int(parsedate_to_datetime(s).timestamp())
    except Exception:
        pass
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def local(tag):
    return tag.rsplit("}", 1)[-1]


def child(el, name):
    for c in el:
        if local(c.tag) == name:
            return c
    return None


def children(el, name):
    return [c for c in el if local(c.tag) == name]


def text(el):
    return ("".join(el.itertext()) if el is not None else "").strip()


NAMES = {"bbci.co.uk": "BBC", "nytimes.com": "New York Times", "independent.co.uk": "The Independent", "lemonde.fr": "Le Monde",
         "livemint.com": "Mint", "mid-day.com": "Mid-day", "scmp.com": "South China Morning Post", "japantimes.co.jp": "Japan Times",
         "abc.net.au": "ABC News (Australia)", "channelnewsasia.com": "CNA", "kyivindependent.com": "Kyiv Independent",
         "rferl.org": "RFE/RL", "thehill.com": "The Hill", "newscientist.com": "New Scientist", "sciencenews.org": "Science News",
         "nature.com": "Nature", "wired.com": "Wired", "techcrunch.com": "TechCrunch", "engadget.com": "Engadget",
         "yourstory.com": "YourStory", "thebetterindia.com": "The Better India", "thelogicalindian.com": "The Logical Indian",
         "medievalists.net": "Medievalists.net", "historyextra.com": "HistoryExtra", "historyhit.com": "History Hit",
         "jstor.org": "JSTOR Daily", "heritagedaily.com": "Heritage Daily", "scroll.in": "Scroll", "goodgoodgood.co": "Good Good Good",
         "bbc.co.uk": "BBC", "bbc.com": "BBC", "npr.org": "NPR", "aljazeera.com": "Al Jazeera", "theguardian.com": "The Guardian",
         "dw.com": "DW", "cbc.ca": "CBC", "skynews.com": "Sky News", "euronews.com": "Euronews", "politico.eu": "Politico Europe",
         "notesfrompoland.com": "Notes from Poland", "thehindu.com": "The Hindu", "feedburner.com": "NDTV", "ndtv.com": "NDTV",
         "hindustantimes.com": "Hindustan Times", "sciencedaily.com": "ScienceDaily", "arstechnica.com": "Ars Technica",
         "theverge.com": "The Verge", "phys.org": "Phys.org", "pcgamer.com": "PC Gamer", "eurogamer.net": "Eurogamer",
         "rockpapershotgun.com": "Rock Paper Shotgun", "polygon.com": "Polygon", "historytoday.com": "History Today",
         "wikipedia.org": "Wikipedia", "wikimedia.org": "Wikimedia Commons", "hnrss.org": "Hacker News", "technologyreview.com": "MIT Technology Review",
         "visualcapitalist.com": "Visual Capitalist", "vividmaps.com": "Vivid Maps", "blogspot.com": "Maps Mania",
         "ourworldindata.org": "Our World in Data", "smithsonianmag.com": "Smithsonian", "publicdomainreview.org": "Public Domain Review",
         "atlasobscura.com": "Atlas Obscura", "quantamagazine.org": "Quanta", "nautil.us": "Nautilus", "positive.news": "Positive News", "goodnewsnetwork.org": "Good News Network",
         "reasonstobecheerful.world": "Reasons to be Cheerful", "optimistdaily.com": "The Optimist Daily",
         "animenewsnetwork.com": "Anime News Network", "theartnewspaper.com": "The Art Newspaper", "artnet.com": "Artnet News",
         "hyperallergic.com": "Hyperallergic", "artnews.com": "ARTnews", "thisiscolossal.com": "Colossal", "openculture.com": "Open Culture", "gamesindustry.biz": "GamesIndustry.biz", "videogameschronicle.com": "VGC"}


def nice_source(name, url):
    host = (urlparse(url).hostname or "").lower()
    for dom, nice in NAMES.items():
        if host == dom or host.endswith("." + dom):
            return nice
    name = re.split(r"\s+(?:[|:–-]{1,2})\s+", name)[0].strip() or host
    return name


def feed_image(el, desc_html=""):
    """Best image URL an RSS item or Atom entry offers, with its width if known."""
    best, best_w = "", -1
    for c in el.iter():
        name = local(c.tag)
        url = c.get("url") or c.get("href") or ""
        if not url or not url.startswith("http"):
            continue
        typ = (c.get("type") or "") + " " + (c.get("medium") or "")
        if name == "thumbnail" or (name in ("content", "enclosure", "link") and ("image" in typ or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I))):
            if name == "link" and c.get("rel") != "enclosure":
                continue
            try:
                w = int(c.get("width") or 0)
            except ValueError:
                w = 0
            if w > best_w:
                best, best_w = url, w
    if not best and desc_html:
        m = re.search(r'<img[^>]+src="(https?://[^"]+)"', desc_html)
        if m:
            best, best_w = html.unescape(m.group(1)), 0
    return best, best_w


def parse_feed_lenient(xml_text):
    """Regex fallback for feeds with broken XML (stray & or HTML in titles)."""
    channel_title = re.search(r"(?is)<channel>.*?<title>(.*?)</title>", xml_text)
    source = strip_html(re.sub(r"<!\[CDATA\[|\]\]>", "", channel_title.group(1))) if channel_title else ""

    def tag(block, name):
        m = re.search(rf"(?is)<{name}[^>]*>(.*?)</{name}>", block)
        return re.sub(r"(?s)<!\[CDATA\[(.*?)\]\]>", r"\1", m.group(1)).strip() if m else ""
    items = []
    for block in re.findall(r"(?is)<item[ >].*?</item>", xml_text)[:40]:
        title = html.unescape(strip_html(tag(block, "title")))
        desc = tag(block, "description")
        img = re.search(r'<(?:media:content|media:thumbnail|enclosure)[^>]+url="([^"]+)"', block)
        items.append({"title": title, "link": html.unescape(strip_html(tag(block, "link"))), "summary": make_summary(desc, title),
                      "image": img.group(1) if img else "", "image_w": 0, "date": to_unix(tag(block, "pubDate")),
                      "category": " ".join(strip_html(c) for c in re.findall(r"(?is)<category[^>]*>(.*?)</category>", block)), "source": source})
    if not items:
        raise ValueError("not an RSS or Atom feed")
    return items


def parse_feed(xml_text):
    try:
        root = ET.fromstring(xml_text.lstrip("\ufeff").encode("utf-8"))
    except ET.ParseError:
        return parse_feed_lenient(xml_text)
    items = []
    if local(root.tag) == "rss" or local(root.tag) == "RDF":
        channel = child(root, "channel")
        source = text(child(channel, "title")) if channel is not None else ""
        entries = children(channel, "item") if channel is not None and children(channel, "item") else children(root, "item")
        for i in entries:
            title = html.unescape(text(child(i, "title")))
            src = source
            s = child(i, "source") if any(local(c.tag) == "source" and c.get("url") for c in i) else None
            if s is not None and text(s):
                src = text(s)
                if title.endswith(" - " + src):
                    title = title[: -len(" - " + src)]
            items.append({"title": title, "link": text(child(i, "link")),
                          "summary": make_summary(text(child(i, "description")), title),
                          "image": feed_image(i, text(child(i, "description")) + text(child(i, "encoded")))[0],
                          "image_w": feed_image(i)[1],
                          "date": to_unix(text(child(i, "pubDate")) or text(child(i, "date"))),
                          "category": " ".join(text(c) for c in children(i, "category")), "source": src})
    elif local(root.tag) == "feed":
        source = text(child(root, "title"))
        for e in children(root, "entry"):
            link = ""
            for l in children(e, "link"):
                if l.get("href") and l.get("rel", "alternate") == "alternate":
                    link = l.get("href"); break
            title = html.unescape(text(child(e, "title")))
            desc = text(child(e, "summary")) or text(child(e, "content"))
            img, img_w = feed_image(e, desc)
            items.append({"title": title, "link": link, "summary": make_summary(desc, title), "image": img, "image_w": img_w,
                          "date": to_unix(text(child(e, "published")) or text(child(e, "updated"))),
                          "category": "", "source": source})
    else:
        raise ValueError("not an RSS or Atom feed")
    return items[:40]


DISCOVER_FLUFF = re.compile(r"\b(deals?|discount|coupon|sale\b|sponsored|horoscope|best .{1,30} to buy|buying guide|how to watch|hints?|answers? (today|for)|wordle|connections|crossword|giveaway|price drop|pre-?order)\b", re.I)


def mostly_latin(t):
    letters = [ch for ch in t if ch.isalpha()]
    return not letters or sum(ch.isascii() for ch in letters) / len(letters) > 0.8


GLOOM = re.compile(r"\b(kill(s|ed|ing)?|dead|deaths?|died|dies|murder\w*|war|attack\w*|shooting|bomb\w*|blast|crash\w*|disaster|tragedy|abuse|assault|rape|terror\w*|hate|racis\w*|crisis|scandal|lawsuit|sued|fraud|layoffs?|recession|threat\w*|warns?|fears?|feared|dying|victims?|injured|arrest\w*|unsafe|pesticides?|toxic|contaminat\w*|recall\w*|banned|fined|probe|fails?|failed|suspend\w*|sacked|controvers\w*|row|outrage|slams?|accus\w*)\b", re.I)


def keep_discover(it):
    if not it["title"] or not it["link"] or not mostly_latin(it["title"]):
        return False
    if it["topic"] == "Positive vibes" and (GLOOM.search(it["title"]) or GLOOM.search((it.get("summary") or "")[:200])):
        return False
    if DISCOVER_FLUFF.search(it["title"]) or OPINION_URL.search(it["link"]):
        return False
    if it["date"] and NOW - it["date"] > 7 * 24 * 3600:
        return False
    return True


HOOK = re.compile(r"\b(why|how|what|who was|strange|bizarre|weird|mystery|mysterious|secret|forgotten|lost|hidden|discovered|unearthed|uncovered|surprising|myth|legend|untold|the story of|real story|truth about|first|oldest|largest|deadliest|greatest)\b", re.I)


def pick_discover(items, per_source=4, hooks=False):
    """Newest posts, mixing sources: take each source's newest, then each source's second newest, and so on.
    Google News results share one slot so they can't crowd out real sources. With hooks, curious titles go first."""
    by_src = {}
    key = (lambda i: (not HOOK.search(i["title"]), -(i["date"] or 0))) if hooks else (lambda i: -(i["date"] or 0))
    for it in sorted(items, key=key):
        by_src.setdefault("google" if it.get("via_google") else it["source"], []).append(it)
    out = []
    for round_ in range(per_source):
        batch = [lst[round_] for lst in by_src.values() if len(lst) > round_]
        out += sorted(batch, key=lambda i: -(i["date"] or 0))
    return out


def keep(it):
    if not it["title"] or not it["link"]:
        return False
    if OPINION.search(it["title"]) or OPINION.search(it["category"]) or OPINION_URL.search(it["link"]):
        return False
    if FLUFF.search(it["title"]) or FLUFF.search(it["category"]):
        return False
    if it["date"] and NOW - it["date"] > 36 * 3600:
        return False
    return True


def tokens(title):
    t = unicodedata.normalize("NFKD", title.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    out = set()
    for w in re.findall(r"[a-z0-9]+", t):
        if len(w) > 2 and w not in STOP:
            w = re.sub(r"ies$", "y", w)
            w = re.sub(r"(?<!s)s$", "", w)
            out.add(w)
    return out


# Place tabs only show stories that mention the place, not everything an outlet from there publishes.
PLACE_WORDS = {
    "India": r"india|indian|indians|delhi|mumbai|bengaluru|bangalore|chennai|kolkata|hyderabad|pune|ahmedabad|jaipur|lucknow|kerala|tamil nadu|karnataka|maharashtra|gujarat|punjab|bihar|bengal|odisha|assam|telangana|andhra|rajasthan|uttar pradesh|madhya pradesh|jharkhand|chhattisgarh|uttarakhand|himachal|haryana|goa|kashmir|manipur|ladakh|modi|bjp|rahul gandhi|lok sabha|rajya sabha|isro|bcci|rupee|sensex|nifty|indigo|air india|adani|ambani|tata|infosys|asansol",
    "Mumbai": r"mumbai|bombay|thane|navi mumbai|bmc|bandra|andheri|dharavi|colaba|worli|juhu|powai|borivali|dadar|kurla|ghatkopar|mmrda|maharashtra|fadnavis|shinde|thackeray|shiv sena|pawar",
    "Poland": r"poland|polish|poles|warsaw|krak[oó]w|gda[nń]sk|wroc[lł]aw|pozna[nń]|[lł][oó]d[zź]|szczecin|lublin|katowice|tusk|nawrocki|duda|sejm|z[lł]oty|polska",
    "Europe": r"europe|european|eu|brussels|von der leyen|eurozone|ecb|schengen|germany|german|berlin|france|french|paris|macron|italy|italian|rome|spain|spanish|madrid|uk|britain|british|london|starmer|ukraine|ukrainian|kyiv|zelensky|russia|russian|moscow|putin|poland|polish|warsaw|netherlands|dutch|belgium|austria|switzerland|swiss|sweden|norway|denmark|finland|iceland|ireland|portugal|greece|greek|turkey|turkish|hungary|orb[aá]n|czech|slovakia|romania|bulgaria|serbia|serbian|croatia|bosnia|kosovo|albania|moldova|belarus|lithuania|latvia|estonia|baltic|nato",
    "US": r"america|american|americans|washington|trump|biden|vance|white house|congress|senate|pentagon|supreme court|new york|california|texas|florida|chicago|los angeles|miami|fed|federal reserve|wall street",
}
PLACE_RE = {k: re.compile(r"\b(" + v + r")\b", re.I) for k, v in PLACE_WORDS.items()}
US_CASE = re.compile(r"\b(US|U\.S\.|USA)\b")


def story_topics(its):
    text = " ".join(i["title"] + " " + (i.get("summary") or "")[:300] for i in its)
    feed_topics = list(dict.fromkeys(i["topic"] for i in its))
    topics = []
    for t in feed_topics:
        if t in PLACE_RE:
            if PLACE_RE[t].search(text) or (t == "US" and US_CASE.search(text)):
                topics.append(t)
        else:
            topics.append(t)
    # A story about a place can show in that place's tab even if it came from another feed.
    for t, rx in PLACE_RE.items():
        if t not in topics and t != "Europe" and (rx.search(text) or (t == "US" and US_CASE.search(text))):
            topics.append(t)
    topics = topics or ["World"]
    # Each story lives in exactly one tab: the most specific one.
    for t in ("Mumbai", "Poland", "India", "US", "Europe", "Science", "Technology", "World"):
        if t in topics:
            return [t]
    return topics[:1]


INTERNATIONAL = {"BBC", "NPR", "Al Jazeera", "The Guardian", "DW", "CBC", "Sky News", "Euronews", "Reuters", "Associated Press", "AP News",
                 "France 24", "The New York Times", "The Washington Post", "Bloomberg", "Financial Times", "The Economist", "CNN", "Politico Europe"}
BIG = re.compile(r"\b(kill(s|ed|ing)?|dead|deaths?|died|dies|earthquake|quake|tsunami|flood(s|ing)?|cyclone|hurricane|wildfire|war|invasion|ceasefire|missile|drone strike|airstrike|attack(s|ed)?|bomb(ing)?|blast|explosion|shooting|coup|protests?|election|elected|votes?|referendum|parliament|government|president|prime minister|minister|cabinet|resigns?|impeach|supreme court|court rules|ruling|verdict|sanctions?|tariffs?|trade deal|treaty|summit|g20|nato|un security council|inflation|recession|interest rates?|central bank|gdp|budget|stock market|crash|outage|hack(ed)?|cyberattack|record|breakthrough|discovery|launch(es|ed)?|first ever|historic|ban(s|ned)?|law|bill passed|strike|evacuat\w+|emergency|pandemic|outbreak)\b", re.I)
MINOR = re.compile(r"\b(special trains?|extra trains?|train services|timetable|schedule|block|diversion|water cut|power cut|road closure|traffic|to be held|will be held|inaugurat\w+|foundation stone|felicitat\w+|wins? over|beat|beats|thrashes?|innings|wickets?|trophy|ipl|ranji|vijay hazare|isl|fc\b|league match|playoffs?|scorecard|showroom|experience centre|launches? (new )?(phone|smartphone|car|suv|variant)|price cut|offers?|sale|celebrates?|anniversary celebration|festival|fair|exhibition opens|awards? ceremony|webinar|workshop|seminar|admissions?|recruitment|vacancies|notification|circular|guidelines issued|training programme|training program|organi[sz]es|to host|duty meet|conclave|awareness (drive|campaign|rally))\b", re.I)


def importance(its):
    text = " ".join(i["title"] for i in its)
    lead_title = its[0]["title"]
    srcs = list(dict.fromkeys(i["source"] for i in its))
    # Outlets reached through Google News count for less than our hand-picked feeds.
    direct = {i["source"] for i in its if not i.get("via_google")}
    weighted = len(direct) + 0.5 * len(set(srcs) - direct)
    intl = len([x for x in srcs if x in INTERNATIONAL])
    score = weighted * 2.5 + min(intl, 4) * 1.5
    if BIG.search(text):
        score += 3
    if MINOR.search(lead_title) and not BIG.search(lead_title):
        score -= 6
    return score


def rank_stories(items):
    # Each group keeps the words of its first headline ("seed") so groups can't snowball.
    clusters = []
    for it in items:
        tk = tokens(it["title"])
        if len(tk) < 2:
            continue
        best, best_sim = None, 0
        for c in clusters:
            inter = len(tk & c["tokens"])
            sim = inter / min(len(tk), len(c["tokens"]))
            if inter >= 2 and sim >= 0.5 and sim > best_sim:
                best, best_sim = c, sim
        if best:
            best["items"].append(it)
        else:
            clusters.append({"tokens": set(tk), "items": [it]})
    # Second pass: merge groups whose seeds describe the same story.
    clusters.sort(key=lambda c: -len(c["items"]))
    merged = []
    for c in clusters:
        for m in merged:
            inter = len(c["tokens"] & m["tokens"])
            if inter >= 3 and inter / min(len(c["tokens"]), len(m["tokens"])) >= 0.4:
                m["items"] += c["items"]
                break
        else:
            merged.append(c)
    clusters = merged
    out = []
    for c in clusters:
        its = c["items"]
        sources = list(dict.fromkeys(i["source"] for i in its))
        best_rank = min(i["rank"] for i in its)
        newest = max(i["date"] or 0 for i in its)
        age_h = (NOW - newest) / 3600 if newest else 24
        score = importance(its) + max(0, 4 - best_rank) * 0.75 + (1 if any(i["rank"] < 10 for i in its) else 0) - age_h / 10
        if (len(sources) < 2 and best_rank >= 5) or score < 2:
            continue
        lead = sorted(its, key=lambda i: (not i["summary"], i["rank"]))[0]
        out.append({"score": round(score, 2), "sources": sources, "topics": story_topics(its),
                    "date": newest, "title": lead["title"], "link": lead["link"], "source": lead["source"],
                    "summary": lead["summary"],
                    "image": lead.get("image") or next((i["image"] for i in its if i.get("image")), ""),
                    "image_w": lead.get("image_w", 0) if lead.get("image") else max([i.get("image_w", 0) for i in its if i.get("image")] or [0]),
                    "alt": [i["link"] for i in its if i is not lead and "news.google.com" not in i["link"]][:3], "_items": its})
    out.sort(key=lambda c: -c["score"])
    # Show each story through the outlet used least so far, so no one outlet dominates.
    used = {}
    for c, its in sorted(((c, c.pop("_items")) for c in out), key=lambda x: -x[0]["score"]):
        options = [i for i in its if i["summary"] or i.get("image")] or its
        lead = min(options, key=lambda i: (used.get(i["source"], 0), not i["summary"], not i.get("image"), i["rank"]))
        used[lead["source"]] = used.get(lead["source"], 0) + 1
        c.update({"title": lead["title"], "link": lead["link"], "source": lead["source"], "summary": lead["summary"] or c["summary"],
                  "image": lead.get("image") or c["image"], "image_w": lead.get("image_w", 0) if lead.get("image") else c["image_w"],
                  "alt": [i["link"] for i in its if i is not lead and "news.google.com" not in i["link"]][:3]})
        c["sources"] = [lead["source"]] + [x for x in c["sources"] if x != lead["source"]]
    return out


SKIP_P = re.compile(r"cookie|subscribe|sign up|newsletter|all rights reserved|javascript|advertis|follow us|download the app", re.I)


def og_image(page):
    for pat in (r'<meta[^>]+(?:property|name)="og:image(?::url)?"[^>]+content="([^"]+)"',
                r'<meta[^>]+content="([^"]+)"[^>]+(?:property|name)="og:image(?::url)?"',
                r'<meta[^>]+name="twitter:image"[^>]+content="([^"]+)"'):
        m = re.search(pat, page)
        if m and m.group(1).startswith("http"):
            return html.unescape(m.group(1))
    return ""


JUNK_P = re.compile(r"^(published|updated|last updated|written by|by\s+[A-Z]|image:|photo:|picture:|file photo|read more|also read|also watch|watch:|follow us|click here|subscribe|sign up|advertisement|share this|copyright|©|getty images|reuters/|ap photo)", re.I)
DATELINE = re.compile(r"^[A-Z][A-Za-z .,'()/-]{2,40}?\s*(\([A-Za-z ]+\))?\s*[:—–-]\s+")


def _similar(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.6


def _json_ld_body(page):
    for m in re.finditer(r'(?is)<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', page):
        try:
            data = json.loads(m.group(1).strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack += d
            elif isinstance(d, dict):
                body = d.get("articleBody")
                if isinstance(body, str) and len(body) > 200:
                    return body
                stack += [v for v in d.values() if isinstance(v, (dict, list))]
    return ""


def clean_paragraphs(raw, title, summary):
    out, seen, total = [], set(), 0
    for t in raw:
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) < 70 or SKIP_P.search(t) or JUNK_P.search(t):
            continue
        t = DATELINE.sub("", t, count=1) if DATELINE.match(t) and len(DATELINE.match(t).group(0)) < 40 else t
        key = t[:80].lower()
        if key in seen or (_similar(t, title) and len(t) < 1.5 * len(title) + 20) or (summary and _similar(t, summary) and len(t) < 1.2 * len(summary) + 20):
            continue
        if summary and (t in summary or summary[:120] in t):
            continue
        seen.add(key); out.append(t); total += len(t)
        if len(out) >= 5 or total > 1600:
            break
    return out if total >= 150 else []


def article_preview(url, title="", summary=""):
    """(paragraphs, og:image) for an article page. Paragraphs that just repeat the headline or TLDR are dropped."""
    if "news.google.com" in url:
        return [], ""
    try:
        page = fetch(url, timeout=15)
    except Exception:
        return [], ""
    body = _json_ld_body(page)
    raw = []
    if body:
        raw = [html.unescape(strip_html(x)) for x in re.split(r"\n+|\s{3,}", body) if x.strip()]
        if len(raw) == 1 and len(raw[0]) > 700:  # one blob: split into ~3-sentence chunks
            sents = re.split(r"(?<=[.!?])\s+(?=[A-Z“\"])", raw[0])
            raw = [" ".join(sents[i:i + 3]) for i in range(0, len(sents), 3)]
    if not body or not clean_paragraphs(raw, title, summary):
        scope = page
        m = re.search(r"(?is)<article[^>]*>(.*?)</article>", page)
        if m and len(m.group(1)) > 500:
            scope = m.group(1)
        raw = [strip_html(pm.group(1)) for pm in re.finditer(r"(?is)<p[^>]*>(.*?)</p>", scope)]
    return clean_paragraphs(raw, title, summary), og_image(page)


def load_feeds():
    feeds = []
    for line in (ROOT / "feeds.txt").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#") or "|" not in line:
            continue
        topic, url = [p.strip() for p in line.split("|", 1)]
        region = ""
        m = re.search(r"\[(\w+)\]\s*$", topic)
        if m:
            region, topic = m.group(1), topic[: m.start()].strip()
        if url.startswith("http"):
            feeds.append((topic.lstrip("+").strip(), url, topic.startswith("+"), region))
    return feeds


import threading
_google_lock = threading.Lock()


def get_feed(f):
    if "news.google.com" in f[1]:
        with _google_lock:  # one Google News request at a time, spaced out, to avoid rate limits
            time.sleep(1.5)
            return _get_feed(f)
    return _get_feed(f)


def _get_feed(f):
    topic, url, discover, region = f
    try:
        items = parse_feed(fetch(url))
        for n, it in enumerate(items):
            it["topic"], it["rank"], it["discover"] = topic, n, discover
            it["via_google"] = "news.google.com" in url
            it["region"] = region
            if "news.google.com" not in url:
                it["source"] = nice_source(it.get("feed_source", it["source"]), url)
        return items, None
    except Exception as e:
        return [], f"{urlparse(url).hostname}: {e}"


def build(fetch_previews=True):
    feeds = load_feeds()
    all_items, failed = [], []
    with ThreadPoolExecutor(8) as ex:
        for items, err in ex.map(get_feed, feeds):
            all_items += items
            if err:
                failed.append(err)
    news_items = [i for i in all_items if not i["discover"]]
    kept = [i for i in news_items if keep(i)]
    seen, uniq = set(), []
    for i in kept:
        if i["link"] in seen:
            continue
        seen.add(i["link"]); uniq.append(i)
    stories = rank_stories(uniq)
    topics = list(dict.fromkeys(t for t, _, d, _r in feeds if not d))
    discover_topics = list(dict.fromkeys(t for t, _, d, _r in feeds if d))
    chosen = stories[:40]
    for t in topics:
        chosen += [s for s in stories if t in s["topics"]][:30]
    chosen = list({id(s): s for s in chosen}.values())
    # Discover: interesting reads, not ranked by popularity.
    disc_items = [i for i in all_items if i["discover"] and keep_discover(i)]
    seen_links = set()
    disc_chosen = []
    for t in discover_topics:
        pool = [i for i in disc_items if i["topic"] == t]
        if t == "Positive vibes":
            is_india = lambda i: i.get("region") == "India" or bool(PLACE_RE["India"].search(i["title"] + " " + (i.get("summary") or "")[:200]))
            india = pick_discover([i for i in pool if is_india(i)], per_source=8)
            world = pick_discover([i for i in pool if not is_india(i)], per_source=4)
            picked = []
            while (india or world) and len(picked) < 30:
                want_india = sum(1 for x in picked if is_india(x)) < 0.7 * (len(picked) + 1)
                src = india if (want_india and india) or not world else world
                picked.append(src.pop(0))
        else:
            picked = pick_discover(pool, per_source=4, hooks=(t == "History"))[:25]
        for n, i in enumerate(picked):
            if i["link"] in seen_links:
                continue
            seen_links.add(i["link"])
            disc_chosen.append({"score": 100 - n, "sources": [i["source"]], "topics": [t, "Discover"], "discover": True,
                                "date": i["date"], "title": i["title"], "link": i["link"], "source": i["source"],
                                "summary": i["summary"], "image": i.get("image", ""), "image_w": i.get("image_w", 0), "alt": []})
    chosen += disc_chosen
    if fetch_previews:
        def prev(s):
            try:
                return _prev(s)
            except Exception:
                return [], s["link"], ""

        def _prev(s):
            img = ""
            for u in [s["link"]] + s["alt"]:
                p, im = article_preview(u, s["title"], s.get("summary", ""))
                img = img or im
                if p:
                    return p, u, img
            return [], s["link"], img
        with ThreadPoolExecutor(8) as ex:
            for s, (p, u, im) in zip(chosen, ex.map(prev, chosen)):
                s["more"], s["more_link"] = p, u
                # Article's own share image is usually sharper than a feed thumbnail.
                if im and (not s["image"] or s["image_w"] < 600):
                    s["image"] = im
    data = {"built": int(NOW), "topics": topics, "discover_topics": discover_topics, "stories": chosen, "failed": failed}
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    app_id_file = ROOT / "cusdis-app-id.txt"
    app_id = app_id_file.read_text(encoding="utf-8").strip() if app_id_file.exists() else ""
    tpl = tpl.replace("/*CUSDIS_APP_ID*/", re.sub(r"[^0-9A-Za-z-]", "", app_id))
    gc_file = ROOT / "giscus-category-id.txt"
    gc = gc_file.read_text(encoding="utf-8").strip() if gc_file.exists() else ""
    tpl = tpl.replace("/*GISCUS_CATEGORY_ID*/", re.sub(r"[^0-9A-Za-z_-]", "", gc))
    dq_file = ROOT / "disqus-shortname.txt"
    dq = dq_file.read_text(encoding="utf-8").strip() if dq_file.exists() else ""
    tpl = tpl.replace("/*DISQUS_SHORTNAME*/", re.sub(r"[^0-9A-Za-z-]", "", dq))
    out = tpl.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text(out, encoding="utf-8")
    for extra in ("manifest.json", "icon.svg"):
        if (ROOT / extra).exists():
            (site / extra).write_text((ROOT / extra).read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Discover: {len(disc_chosen)} picks from {len(disc_items)} items; per source:",
          dict(sorted({src: sum(1 for d in disc_chosen if d['source'] == src) for src in {d['source'] for d in disc_chosen}}.items())))
    print(f"{len(all_items)} items from {len(feeds) - len(failed)}/{len(feeds)} feeds -> {len(stories)} stories, {len(chosen)} shown")
    for f in failed:
        print("  failed:", f)
    for s in stories[:15]:
        print(f"  {s['score']:6.2f}  {len(s['sources'])} outlets  {s['title']}")


if __name__ == "__main__":
    build(fetch_previews="--no-previews" not in sys.argv)
