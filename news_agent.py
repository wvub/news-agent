#!/usr/bin/env python3
"""
Comprehensive News Agent - Fetches, analyzes, and serves curated news.

Pipeline:  fetch (RSS + Reddit + social) -> sentiment -> dedup/similarity ->
           trends -> Gemini impact analysis (cached) -> fact-check flags ->
           optional translations -> outputs (news.json, snapshots, quiz,
           history index, source health) -> optional email digest.
"""
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape

import feedparser
import requests
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from textblob import TextBlob

import email_digest
import fact_checker
import news_quiz
import translator

# ========== TIMEZONE CONFIG ==========
IST = timezone(timedelta(hours=5, minutes=30))  # Indian Standard Time (UTC+5:30)


def get_ist_time():
    """Get current time in Indian Standard Time"""
    return datetime.now(IST)


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ========== CONFIG ==========
def gnews(country="US", topic=None, lang="en"):
    """Google News RSS: aggregates thousands of publishers. topic: WORLD, NATION,
    BUSINESS, TECHNOLOGY, ENTERTAINMENT, SPORTS, SCIENCE, HEALTH or None (top stories)."""
    base = "https://news.google.com/rss"
    path = f"/headlines/section/topic/{topic}" if topic else ""
    return f"{base}{path}?hl={lang}-{country}&gl={country}&ceid={country}:{lang}"


SECTORS = {
    "World": [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.aljazeera.com/xml/rss/all.xml",
        "https://feeds.npr.org/1004/rss.xml",
        gnews("US", "WORLD"),
    ],
    "India": [
        "https://feeds.feedburner.com/ndtvnews-top-stories",
        "https://www.thehindu.com/news/national/feeder/default.rss",
        "https://indianexpress.com/section/india/feed/",
        gnews("IN"),
    ],
    "Asia": [
        "https://feeds.bbci.co.uk/news/world/asia/rss.xml",
        "https://www.scmp.com/rss/91/feed",
        "https://www.channelnewsasia.com/rssfeeds/8395986",
        gnews("SG"),
    ],
    "Europe": [
        "https://feeds.bbci.co.uk/news/world/europe/rss.xml",
        "https://rss.dw.com/rdf/rss-en-all",
        "https://www.france24.com/en/europe/rss",
        gnews("GB"),
    ],
    "America": [
        "https://feeds.npr.org/1001/rss.xml",
        "https://www.cbc.ca/webfeed/rss/rss-topstories",
        "https://feeds.bbci.co.uk/news/world/latin_america/rss.xml",
        gnews("US", "NATION"),
    ],
    "Africa": [
        "https://feeds.bbci.co.uk/news/world/africa/rss.xml",
        "https://allafrica.com/tools/headlines/rdf/latest/headlines.rdf",
        "https://www.premiumtimesng.com/feed",
        gnews("NG"),
    ],
    "Middle East": [
        "https://feeds.bbci.co.uk/news/world/middle_east/rss.xml",
        "https://www.middleeasteye.net/rss",
        gnews("AE"),
    ],
    "Markets": [
        "https://feeds.marketwatch.com/marketwatch/topstories/",
        "https://www.cnbc.com/id/100003114/device/rss/rss.html",
        "https://feeds.bloomberg.com/markets/news.rss",
        gnews("US", "BUSINESS"),
    ],
    "Tech/AI": [
        "https://techcrunch.com/feed/",
        "https://www.theverge.com/rss/index.xml",
        "https://feeds.arstechnica.com/arstechnica/index",
        gnews("US", "TECHNOLOGY"),
    ],
    "Crypto": [
        "https://www.coindesk.com/arc/outboundfeeds/rss/",
        "https://cointelegraph.com/rss",
        "https://decrypt.co/feed",
    ],
    "Science": [
        "https://www.sciencedaily.com/rss/top/science.xml",
        "https://www.space.com/feeds/all",
        "https://www.nature.com/nature.rss",
        "https://phys.org/rss-feed/",
    ],
    "Health": [
        "https://www.who.int/rss-feeds/news-english.xml",
        "https://www.statnews.com/feed/",
        "https://www.sciencedaily.com/rss/health_medicine.xml",
        gnews("US", "HEALTH"),
    ],
    "Sports": [
        "https://feeds.bbci.co.uk/sport/rss.xml",
        "https://www.skysports.com/rss/12040",
        gnews("US", "SPORTS"),
    ],
    "Entertainment": [
        "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml",
        "https://variety.com/feed/",
        gnews("US", "ENTERTAINMENT"),
    ],
}

REDDIT_SUBS = {
    "World": ["worldnews", "geopolitics", "news"],
    "Markets": ["stocks", "investing", "wallstreetbets"],
    "Tech/AI": ["technology", "artificial", "MachineLearning"],
    "Crypto": ["CryptoCurrency", "Bitcoin"],
    "Science": ["science", "space", "astronomy"],
    "Health": ["Health", "Medicine"],
}

# Short display names by domain (falls back to the feed's own title)
FEED_NAMES = {
    "bbci.co.uk": "BBC", "aljazeera.com": "Al Jazeera", "theguardian.com": "The Guardian", "npr.org": "NPR",
    "marketwatch.com": "MarketWatch", "cnbc.com": "CNBC", "bloomberg.com": "Bloomberg",
    "techcrunch.com": "TechCrunch", "theverge.com": "The Verge", "arstechnica.com": "Ars Technica",
    "coindesk.com": "CoinDesk", "cointelegraph.com": "Cointelegraph", "decrypt.co": "Decrypt",
    "sciencedaily.com": "ScienceDaily", "space.com": "Space.com", "nature.com": "Nature",
    "phys.org": "Phys.org", "news.google.com": "Google News", "ndtv.com": "NDTV",
    "feedburner.com": "NDTV", "thehindu.com": "The Hindu", "indianexpress.com": "Indian Express",
    "scmp.com": "SCMP", "channelnewsasia.com": "CNA", "dw.com": "DW", "france24.com": "France 24",
    "cbc.ca": "CBC", "allafrica.com": "AllAfrica", "premiumtimesng.com": "Premium Times",
    "middleeasteye.net": "Middle East Eye", "timesofisrael.com": "Times of Israel", "skysports.com": "Sky Sports",
    "variety.com": "Variety", "who.int": "WHO", "statnews.com": "STAT",
}


def feed_display_name(url, title):
    host = url.split("/")[2]
    for domain, name in FEED_NAMES.items():
        if host == domain or host.endswith("." + domain):
            return name
    return clean_html(title)[:30] or host


def bing_news(query):
    """Bing News search as RSS: links point through Bing, the real URL is in the 'url' parameter."""
    from urllib.parse import quote_plus
    return f"https://www.bing.com/news/search?q={quote_plus(query)}&format=rss&setlang=en-US"


# Topic sections. Stories are tagged by AI + keywords from every feed; these searches add more.
TOPIC_SECTIONS = ["War", "Donald Trump"]
TOPIC_FEEDS = [
    ("Donald Trump", "America", bing_news("Donald Trump")),
    ("Donald Trump", "America", bing_news("Trump administration")),
    ("War", "World", bing_news("war")),
    ("War", "World", bing_news("ceasefire")),
]
TOPIC_PER_FEED = 12
TRUMP_ARCHIVE_FILE = "trump_archive.json"
TRUMP_ARCHIVE_DAYS = 30

WAR_STRONG = re.compile(r"\b(airstrikes?|air strikes?|drone (?:strike|attack)s?|shelling|bombardment|bombing|ceasefire|cease-fire|truce|"
                        r"invasion|invaded|troops|missiles?|hostages?|front ?line|artillery|armed forces|armed groups?|militants?|"
                        r"rebels?|insurgents?|hamas|hezbollah|houthis?|rsf|genocide|massacre|warships?|war crimes?|"
                        r"killed in (?:an? )?(?:strike|attack|raid|bombing))\b", re.I)
WAR_WEAK = re.compile(r"\b(war|wars|warfare|military|army|soldiers|conflict|fighting|clashes|coup|nato|offensive|"
                      r"nuclear weapons?|defen[cs]e pact|occupation)\b", re.I)
NOT_WAR = re.compile(r"\b(trade|price|culture|tariff|console|streaming|talent|bidding|chip|browser|format) wars?\b", re.I)
TRUMP_RE = re.compile(r"\btrump\b", re.I)


def war_score(text):
    text = NOT_WAR.sub("", text)
    return len(WAR_STRONG.findall(text)) * 2 + len({w.lower() for w in WAR_WEAK.findall(text)})


def tag_topics(items):
    """War / Donald Trump tags: the AI's judgement when we have it, keyword rules otherwise."""
    for it in items:
        text = " ".join(str(it.get(k) or "") for k in ("title", "summary", "summary_short", "why"))
        topics = set(it.get("topics_hint") or [])
        ai_war, ai_trump = it.get("ai_war"), it.get("ai_trump")
        if ai_war is True or (ai_war is None and war_score(text) >= 2 and it["sector"] not in ("Sports", "Entertainment")):
            topics.add("War")
        if ai_trump is True or TRUMP_RE.search(text):
            topics.add("Donald Trump")
        it["topics"] = [t for t in TOPIC_SECTIONS if t in topics]
    return items


def update_trump_archive(items):
    """Keep every Donald Trump story for 30 days so the section covers a full month."""
    try:
        with open(TRUMP_ARCHIVE_FILE) as f:
            arch = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        arch = {}
    since = arch.get("since") or utc_now_iso()
    stored = {i["id"]: i for i in arch.get("items", [])}
    now = datetime.now(timezone.utc)
    keep = ("id", "title", "link", "sector", "source", "source_name", "published", "image", "summary_short",
            "why", "effect", "impact", "category", "topics", "keywords", "sentiment_label", "sentiment_score")
    for it in items:
        if "Donald Trump" in it.get("topics", []):
            entry = {k: it.get(k) for k in keep}
            entry["first_seen"] = stored.get(it["id"], {}).get("first_seen") or utc_now_iso()
            stored[it["id"]] = entry

    def when(e):
        for v in (e.get("published"), e.get("first_seen")):
            try:
                return parsedate_to_datetime(v) if v and not v[:4].isdigit() else datetime.fromisoformat(v)
            except (TypeError, ValueError):
                continue
        return now
    fresh = [e for e in stored.values() if now - when(e) <= timedelta(days=TRUMP_ARCHIVE_DAYS)]
    fresh.sort(key=when, reverse=True)
    with open(TRUMP_ARCHIVE_FILE, "w") as f:
        json.dump({"since": since, "items": fresh}, f, indent=1, ensure_ascii=False)
    return since, fresh


def fetch_topic_items(seen):
    """Extra stories for the War and Donald Trump sections from news searches."""
    from urllib.parse import parse_qs, urlparse
    items = []
    fetched = parallel_fetch([u for _, _, u in TOPIC_FEEDS])
    for topic, sector, url in TOPIC_FEEDS:
        name = f"Bing News: {topic}"
        feed, err = fetched[url]
        if err:
            log_source_failure(url, sector, err)
            continue
        added = 0
        for e in feed.entries:
            if added >= TOPIC_PER_FEED:
                break
            title = (e.get("title") or "").strip()
            key = title_key(title)
            if not title or key in seen or is_stale(e):
                continue
            seen.add(key)
            link = e.get("link", "")
            real = parse_qs(urlparse(link).query).get("url")
            if real:
                link = real[0]
            publisher = clean_html(e.get("news_source") or e.get("source", {}).get("title", "") or "") or "Bing News"
            image = e.get("news_image") or extract_image(e)
            it = make_item(sector, title, link, e.get("summary", ""), e.get("published", ""), "rss", publisher,
                           image if str(image).startswith("http") else "")
            it["topics_hint"] = [topic]
            items.append(it)
            added += 1
        log_source_success(url, sector, added)
    return items


# Platform sources: (source id, display name, feed url, sector)
SOCIAL_SOURCES = [
    ("hacker_news", "Hacker News", "https://hnrss.org/frontpage", "Tech/AI"),
    ("producthunt", "Product Hunt", "https://www.producthunt.com/feed", "Tech/AI"),
    ("youtube", "YouTube · Al Jazeera", "https://www.youtube.com/feeds/videos.xml?channel_id=UCNye-wNBqNL5ZzHSJj3l8Bg", "World"),
    ("youtube", "YouTube · DW News", "https://www.youtube.com/feeds/videos.xml?channel_id=UCknLrEdhRCp1aegoMqRaCZg", "Europe"),
    ("youtube", "YouTube · BBC News", "https://www.youtube.com/feeds/videos.xml?channel_id=UC16niRr50-MSBwiO3YDb3RA", "World"),
]

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
REDDIT_UA = os.environ.get("REDDIT_USER_AGENT", "python:news-agent:v3.0 (personal news dashboard)")
REDDIT_CLIENT_ID = os.environ.get("REDDIT_CLIENT_ID", "")
REDDIT_CLIENT_SECRET = os.environ.get("REDDIT_CLIENT_SECRET", "")
REDDIT_PER_SUB = 5
REDDIT_MIN_SCORE = 20
MAX_PER_SECTOR = 12      # articles per sector
MAX_PER_FEED = 4         # cap per feed so every source in a sector gets a share
SOCIAL_PER_SOURCE = 5
HTTP_TIMEOUT = 20

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
# Tried in order; the first model that exists for this key is used.
# Preferred models, tried in order. Models the key can't use are skipped, and
# any other available Flash models are discovered at runtime (see gemini_models()).
GEMINI_PREFERRED = [m for m in [os.environ.get("GEMINI_MODEL", "").strip(),
                                "gemini-flash-latest", "gemini-flash-lite-latest"] if m]
GEMINI_BATCH = 20
GEMINI_TIMEOUT = 60
AI_TIME_BUDGET = 300  # seconds per run; unfinished items are retried next run
AI_MAX_NEW_ITEMS = int(os.environ.get("AI_MAX_NEW_ITEMS", "200"))

TRANSLATE_LANGS = [l.strip() for l in os.environ.get("TRANSLATE_LANGS", "").split(",") if l.strip()]

DB_PATH = "news_history.db"
NEWS_FILE = "news.json"
HEALTH_FILE = "source_health.json"
HISTORY_DIR = pathlib.Path("history")
HISTORY_INDEX_FILE = "history_index.json"
MAX_SNAPSHOTS = 100

STOPWORDS = set("""
a about above after again against all also am an and any are aren as at be because been before
being below between both but by can cannot could did didn do does doesn doing don down during each
few for from further had has have having he her here hers herself him himself his how i if in into
is isn it its itself just let me more most my myself new news no nor not now of off on once only or
other our ours ourselves out over own said same says say she should so some such than that the their
theirs them themselves then there these they this those through to too under until up very was
wasn we were what when where which while who whom why will with would you your yours yourself
yourselves year years week weeks today first last could after over than more most many much
make makes made like just into been being their there these those what when where which while
amid back still well even every here time times report reports according people week months
best already ahead against across another around because before between during through under
whether without within become becomes biggest big next show shows told year's latest update
reddit score comments article link hacker product hunt https http www html
discussion discussions thread launch launched
""".split())


# ========== HTTP ==========
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": BROWSER_UA,
                        "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"})


def fetch_feed(url):
    """Download and parse a feed with a real timeout. Raises on failure / empty feed."""
    r = SESSION.get(url, timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    if not feed.entries:
        reason = getattr(feed, "bozo_exception", None) or "no entries"
        raise ValueError(f"empty feed ({reason})")
    return feed


def clean_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()


# ========== SOURCE HEALTH (persisted in git as JSON) ==========
_HEALTH = {}


def load_health():
    global _HEALTH
    try:
        with open(HEALTH_FILE) as f:
            _HEALTH = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        _HEALTH = {}


def _health_entry(source, sector):
    h = _HEALTH.setdefault(source, {"source": source, "sector": sector, "last_success": None,
                                    "last_failure": None, "success_count": 0, "failure_count": 0,
                                    "last_error": None, "last_items": 0})
    h["sector"] = sector
    return h


def log_source_success(source, sector, n_items=0):
    h = _health_entry(source, sector)
    h["last_success"] = utc_now_iso()
    h["success_count"] += 1
    h["last_items"] = n_items


def log_source_failure(source, sector, error):
    h = _health_entry(source, sector)
    h["last_failure"] = utc_now_iso()
    h["failure_count"] += 1
    h["last_error"] = str(error)[:200]
    print(f"  ✗ Source error {source}: {str(error)[:150]}")


def configured_sources():
    names = {url for urls in SECTORS.values() for url in urls}
    names |= {f"r/{sub}" for subs in REDDIT_SUBS.values() for sub in subs}
    names |= {name for _, name, _, _ in SOCIAL_SOURCES}
    names |= {url for _, _, url in TOPIC_FEEDS}
    return names


def save_health():
    for source in set(_HEALTH) - configured_sources():
        del _HEALTH[source]  # feed was removed from the config
    with open(HEALTH_FILE, "w") as f:
        json.dump(_HEALTH, f, indent=1, sort_keys=True)


def health_list():
    rows = list(_HEALTH.values())
    for h in rows:
        h["healthy"] = bool(h["last_success"]) and (not h["last_failure"] or h["last_success"] >= h["last_failure"])
    return sorted(rows, key=lambda h: (h["healthy"], h["source"]))


# ========== DATABASE (local history; gitignored) ==========
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute('''CREATE TABLE IF NOT EXISTS articles (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, link TEXT, sector TEXT, source TEXT,
        summary TEXT, published TEXT, fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        sentiment_score REAL, sentiment_label TEXT, impact TEXT, why TEXT, effect TEXT,
        content_hash TEXT, keywords TEXT, related_articles TEXT, embedding TEXT)''')
    conn.commit()
    conn.close()


def save_to_db(items):
    conn = sqlite3.connect(DB_PATH)
    for item in items:
        try:
            conn.execute('''INSERT INTO articles
                (id, title, link, sector, source, summary, published, sentiment_score,
                 sentiment_label, impact, why, effect, content_hash, keywords, related_articles)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET impact=excluded.impact, why=excluded.why,
                  effect=excluded.effect, sentiment_score=excluded.sentiment_score,
                  sentiment_label=excluded.sentiment_label, related_articles=excluded.related_articles''',
                (item.get("id"), item.get("title"), item.get("link"), item.get("sector"),
                 item.get("source"), item.get("summary"), item.get("published"),
                 item.get("sentiment_score", 0.0), item.get("sentiment_label", "Neutral 😐"),
                 item.get("impact"), item.get("why"), item.get("effect"),
                 compute_content_hash(item.get("title", "")), json.dumps(item.get("keywords", [])),
                 json.dumps(item.get("related", []))))
        except Exception as e:
            print(f"DB save error: {e}")
    conn.commit()
    conn.close()


# ========== SENTIMENT ==========
def analyze_sentiment(text):
    try:
        polarity = float(TextBlob(text[:500]).sentiment.polarity)
    except Exception:
        polarity = 0.0
    if polarity > 0.1:
        label = "Positive 😊"
    elif polarity < -0.1:
        label = "Negative 😞"
    else:
        label = "Neutral 😐"
    return round(polarity, 3), label


# ========== DEDUP & SIMILARITY ==========
def compute_content_hash(text):
    return hashlib.md5(text.lower().encode()).hexdigest()


def title_key(title):
    return re.sub(r"\W+", "", title.lower())[:60]


def find_similar_articles(items, threshold=0.4):
    """Return list of (i, j, score) pairs of near-duplicate stories (TF-IDF cosine)."""
    if len(items) < 2:
        return []
    texts = [f"{it['title']} {it['title']} {it['summary'][:300]}" for it in items]
    try:
        matrix = TfidfVectorizer(stop_words="english", max_features=5000).fit_transform(texts)
        sim = cosine_similarity(matrix)
    except ValueError:
        return []
    pairs = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if sim[i][j] >= threshold:
                pairs.append((i, j, float(sim[i][j])))
    return pairs


CLUSTER_THRESHOLD = 0.33     # similarity to the lead story of an event
CLUSTER_CHAIN = 0.5          # or this similar to any story already in the event


def cluster_events(items):
    """Group stories about the same event. Each event gets one primary story (the best one);
    the others are listed under it as "also covered by". Returns the number of events with >1 story."""
    for it in items:
        it.update(primary=True, event_of=None, coverage=[])
    if len(items) < 2:
        return 0
    texts = [f"{it['title']} {it['title']} {it['summary'][:300]}" for it in items]
    try:
        sim = cosine_similarity(TfidfVectorizer(stop_words="english", max_features=5000).fit_transform(texts))
    except ValueError:
        return 0
    rank = {"🔴": 0, "🟡": 1, "🟢": 2}

    def quality(n):
        it = items[n]
        return (rank.get((it.get("impact") or "🟡")[0], 1), it["source"] == "youtube", not it.get("image"),
                not it.get("ai_analyzed"), -len(it.get("summary_short") or it.get("summary") or ""))

    used, events = set(), 0
    for i in sorted(range(len(items)), key=quality):
        if i in used:
            continue
        used.add(i)
        members = [j for j in range(len(items)) if j not in used and sim[i][j] >= CLUSTER_THRESHOLD]
        members += [j for j in range(len(items)) if j not in used and j not in members
                    and any(sim[m][j] >= CLUSTER_CHAIN for m in members)]
        if not members:
            continue
        events += 1
        used.update(members)
        group = [i] + members
        # prefer a written article (with a photo and AI analysis) as the event's main card
        best = min(group, key=lambda n: (items[n]["source"] == "youtube", not items[n].get("image"),
                                         not items[n].get("ai_analyzed"), quality(n)))
        if best != i and rank.get((items[best].get("impact") or "🟡")[0], 1) > rank.get((items[i].get("impact") or "🟡")[0], 1):
            items[best]["impact"] = items[i]["impact"]  # the event is as big as its biggest report
        members = [n for n in group if n != best]
        lead = items[best]
        for j in sorted(members, key=quality):
            items[j].update(primary=False, event_of=lead["id"])
            lead["coverage"].append(items[j]["id"])
        if not lead.get("image"):  # borrow a photo from another outlet covering the same event
            lead["image"] = next((items[j]["image"] for j in members if items[j].get("image")), "")
    return events


def attach_related(items, pairs):
    related = defaultdict(set)
    for i, j, _ in pairs:
        related[i].add(j)
        related[j].add(i)
    for idx, it in enumerate(items):
        it["related"] = [items[j]["id"] for j in sorted(related.get(idx, []))]
        it["cross_sector"] = len({items[j]["sector"] for j in related.get(idx, [])} - {it["sector"]}) > 0


# ========== KEYWORDS & TRENDS ==========
def extract_keywords(text, max_keywords=5):
    words = re.findall(r"\b[a-zA-Z][a-zA-Z\-]{3,}\b", text)
    freq = defaultdict(int)
    for w in words:
        lw = w.lower().strip("-")
        if lw in STOPWORDS or len(lw) < 4:
            continue
        freq[lw] += 1
    return sorted(freq.items(), key=lambda x: (-x[1], x[0]))[:max_keywords]


def detect_trends(items, top_n=15):
    """Trending keywords: counted once per article, ranked by article spread."""
    kw = defaultdict(lambda: {"count": 0, "sectors": set(), "articles": []})
    for idx, it in enumerate(items):
        for word in set(it.get("keywords", [])):
            kw[word]["count"] += 1
            kw[word]["sectors"].add(it["sector"])
            kw[word]["articles"].append(it["id"])
    trends = [
        {"keyword": k, "frequency": v["count"], "sectors": sorted(v["sectors"]),
         "article_count": len(v["articles"]), "articles": v["articles"][:20]}
        for k, v in kw.items() if v["count"] >= 2
    ]
    trends.sort(key=lambda t: (-t["frequency"], -len(t["sectors"]), t["keyword"]))
    return trends[:top_n]


MAX_AGE_DAYS = 7  # skip stale entries (some feeds keep years-old articles)


def is_stale(entry):
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return False
    try:
        return datetime(*t[:6], tzinfo=timezone.utc) < datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    except (TypeError, ValueError):
        return False


_IMG_EXT = re.compile(r"\.(jpe?g|png|webp|gif|avif)(\?|$)", re.I)


def _upgrade_image(url):
    # BBC thumbnails are 240px wide; the same image exists at 976px
    return re.sub(r"(ichef\.bbci\.co\.uk/(?:ace/standard|news))/\d{2,4}/", r"\1/976/", url)


def extract_image(entry):
    """Best-effort story image from an RSS/Atom entry (media tags, enclosures, or <img> in the HTML)."""
    candidates = []
    for key in ("media_content", "media_thumbnail"):
        for m in entry.get(key) or []:
            url = m.get("url", "")
            kind = (m.get("type") or m.get("medium") or "").lower()
            if url and ("image" in kind or key == "media_thumbnail" or _IMG_EXT.search(url)):
                try:
                    width = int(m.get("width") or 0)
                except ValueError:
                    width = 0
                candidates.append((width, url))
    for l in entry.get("links") or []:
        if (l.get("type") or "").startswith("image/") and l.get("href"):
            candidates.append((0, l["href"]))
    for e in entry.get("enclosures") or []:
        if (e.get("type") or "").startswith("image/") and e.get("href"):
            candidates.append((0, e["href"]))
    if not candidates:
        html = entry.get("summary", "") + " ".join(c.get("value", "") for c in entry.get("content") or [])
        for m in re.finditer(r"<img[^>]+src=[\"']([^\"']+)[\"']", html, re.I):
            candidates.append((0, unescape(m.group(1))))
    for _, url in sorted(candidates, key=lambda c: -c[0]):
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith("http") and not re.search(r"pixel|tracking|feedburner|1x1|spacer|blank\.gif", url, re.I):
            return _upgrade_image(url)
    return ""


def make_item(sector, title, link, summary, published, source, source_name, image=""):
    title = clean_html(title)
    summary = clean_html(summary)[:500]
    score, label = analyze_sentiment(f"{title} {summary}")
    return {
        "id": compute_content_hash(title + link),
        "sector": sector,
        "title": title,
        "link": link,
        "summary": summary,
        "published": published,
        "source": source,
        "source_name": source_name,
        "sentiment_score": score,
        "sentiment_label": label,
        "keywords": [k for k, _ in extract_keywords(f"{title} {title} {summary}")],
        "image": image,
    }


# ========== RSS ==========
def parallel_fetch(urls):
    """Fetch many feeds at once. Returns {url: (feed, error)}."""
    def one(url):
        try:
            return url, fetch_feed(url), None
        except Exception as e:
            return url, None, e
    urls = list(dict.fromkeys(urls))
    google = [u for u in urls if "news.google.com" in u]
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = {u: (f, e) for u, f, e in pool.map(one, [u for u in urls if u not in google])}
    # Google News answers 503 when hit with many requests at once: ask one feed at a time, retry once
    for n, url in enumerate(google):
        if n:
            time.sleep(1.5)
        _, feed, err = one(url)
        if err and "503" in str(err) or err and "429" in str(err):
            time.sleep(5)
            _, feed, err = one(url)
        results[url] = (feed, err)
    return results


def split_google_title(entry):
    """Google News titles look like 'Headline - Publisher'."""
    title = (entry.get("title") or "").strip()
    publisher = (entry.get("source") or {}).get("title", "")
    if publisher and title.endswith(" - " + publisher):
        title = title[: -len(publisher) - 3].strip()
    elif " - " in title:
        title, publisher = title.rsplit(" - ", 1)
    return title, publisher.strip() or "Google News"


def fetch_items(seen):
    items = []
    fetched = parallel_fetch([u for urls in SECTORS.values() for u in urls])
    for sector, urls in SECTORS.items():
        per_feed = {}
        for url in urls:
            feed, err = fetched[url]
            if err:
                log_source_failure(url, sector, err)
                continue
            per_feed[url] = (feed_display_name(url, feed.feed.get("title", "")), feed.entries)
            log_source_success(url, sector, len(feed.entries))
        # round-robin across feeds so one source can't fill the whole sector
        count, depth = 0, 0
        while count < MAX_PER_SECTOR and depth < MAX_PER_FEED:
            added_this_round = False
            for url, (name, entries) in per_feed.items():
                if count >= MAX_PER_SECTOR or depth >= len(entries):
                    continue
                e = entries[depth]
                if is_stale(e):
                    continue
                source, source_name, summary = "rss", name, e.get("summary", "")
                if "news.google.com" in url:
                    title, source_name = split_google_title(e)
                    source, summary = "google_news", ""  # Google's summary just repeats the headline
                else:
                    title = (e.get("title") or "").strip()
                key = title_key(title)
                if not title or key in seen:
                    continue
                seen.add(key)
                items.append(make_item(sector, title, e.get("link", ""), summary,
                                       e.get("published", e.get("updated", "")), source, source_name,
                                       extract_image(e)))
                count += 1
                added_this_round = True
            depth += 1
            if not added_this_round and all(depth >= len(en) for _, en in per_feed.values()):
                break
    return items


# ========== REDDIT ==========
def reddit_token():
    if not (REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET):
        return None
    try:
        r = requests.post("https://www.reddit.com/api/v1/access_token",
                          auth=(REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET),
                          data={"grant_type": "client_credentials"},
                          headers={"User-Agent": REDDIT_UA}, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        return r.json().get("access_token")
    except Exception as e:
        print(f"  ✗ Reddit OAuth failed: {e}")
        return None


def _reddit_json(sub, token):
    if token:
        url = f"https://oauth.reddit.com/r/{sub}/rising?limit={REDDIT_PER_SUB * 2}&raw_json=1"
        headers = {"User-Agent": REDDIT_UA, "Authorization": f"bearer {token}"}
    else:
        url = f"https://www.reddit.com/r/{sub}/rising.json?limit={REDDIT_PER_SUB * 2}&raw_json=1"
        headers = {"User-Agent": REDDIT_UA}
    r = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    return [p.get("data", {}) for p in r.json().get("data", {}).get("children", [])]


def _reddit_rss(sub):
    """Fallback when the JSON API is blocked (common on cloud IPs). No scores available."""
    r = requests.get(f"https://old.reddit.com/r/{sub}/rising/.rss", headers={"User-Agent": REDDIT_UA},
                     timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    if not feed.entries:
        raise ValueError("empty RSS")
    return [{"title": e.get("title", ""), "permalink": e.get("link", "").replace("https://old.reddit.com", ""),
             "selftext": clean_html(e.get("summary", ""))[:400], "score": None,
             "created_utc": None} for e in feed.entries]


def fetch_reddit_items(seen):
    items = []
    token = reddit_token()
    for sector, subs in REDDIT_SUBS.items():
        for sub in subs:
            name = f"r/{sub}"
            try:
                try:
                    posts = _reddit_json(sub, token)
                except Exception as json_err:
                    try:
                        posts = _reddit_rss(sub)
                    except Exception as rss_err:
                        raise RuntimeError(f"json: {json_err}; rss: {rss_err}")
                added = 0
                for d in posts:
                    if added >= REDDIT_PER_SUB:
                        break
                    if d.get("stickied") or d.get("is_video") or d.get("over_18"):
                        continue
                    score = d.get("score")
                    if score is not None and score < REDDIT_MIN_SCORE:
                        continue
                    title = (d.get("title") or "").strip()
                    key = title_key(title)
                    if not title or key in seen:
                        continue
                    seen.add(key)
                    link = d.get("permalink", "")
                    if link.startswith("/"):
                        link = "https://www.reddit.com" + link
                    flair = d.get("link_flair_text") or ""
                    score_txt = f" | score {score}" if score is not None else ""
                    summary = f"[Reddit {name}{score_txt}] {flair} {d.get('selftext', '')[:400]}".strip()
                    published = ""
                    if d.get("created_utc"):
                        published = datetime.fromtimestamp(d["created_utc"], timezone.utc).strftime(
                            "%a, %d %b %Y %H:%M:%S GMT")
                    thumb = d.get("thumbnail") or ""
                    items.append(make_item(sector, title, link, summary, published, "reddit", name,
                                           thumb if thumb.startswith("http") else ""))
                    added += 1
                log_source_success(name, sector, added)
            except Exception as e:
                log_source_failure(name, sector, e)
            time.sleep(0.5 if token else 1.0)  # stay well under Reddit rate limits
    return items


# ========== SOCIAL ==========
def fetch_social_items(seen):
    items = []
    feeds = parallel_fetch([url for _, _, url, _ in SOCIAL_SOURCES])
    for source, name, url, sector in SOCIAL_SOURCES:
        feed, err = feeds[url]
        if err:
            log_source_failure(name, sector, err)
            continue
        added = 0
        for e in feed.entries:
            if added >= SOCIAL_PER_SOURCE:
                break
            title = (e.get("title") or "").strip()
            key = title_key(title)
            if not title or key in seen or is_stale(e):
                continue
            seen.add(key)
            summary = clean_html(e.get("summary", "") or e.get("media_description", ""))
            if source == "hacker_news":
                summary = ""  # HN RSS summary is just a "Comments" link
            items.append(make_item(sector, title, e.get("link", ""), f"[{name}] {summary}".strip(),
                                   e.get("published", e.get("updated", "")), source, name, extract_image(e)))
            added += 1
        log_source_success(name, sector, added)
    return items


# ========== AI ANALYSIS (Gemini REST API, cached per article) ==========
VALID_IMPACTS = {"high": "🔴 High", "medium": "🟡 Medium", "low": "🟢 Low"}
AI_FIELDS = ("impact", "why", "effect", "summary_short", "category", "ai_war", "ai_trump")


def normalize_impact(value):
    v = (value or "").lower()
    for k, label in VALID_IMPACTS.items():
        if k in v:
            return label
    return "🟡 Medium"


_working_model = None
_model_list = None
_struggling = set()  # models that timed out / were overloaded this run: tried last


def _model_sort_key(name):
    nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)", name)[:1]] or [0.0]
    return (-nums[0], "lite" in name, "preview" in name or "exp" in name, name)


def gemini_models():
    """Preferred models that exist for this key, then other Flash models newest-first."""
    global _model_list
    if _model_list is not None:
        return _model_list
    available = []
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 1000},
                         headers={"x-goog-api-key": GEMINI_KEY}, timeout=20)
        r.raise_for_status()
        for m in r.json().get("models", []):
            name = m.get("name", "").removeprefix("models/")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            if "flash" not in name or re.search(r"image|tts|audio|live|embed|thinking|vision", name):
                continue
            available.append(name)
    except Exception as e:
        print(f"  (could not list Gemini models: {e}; using defaults)")
        _model_list = GEMINI_PREFERRED
        return _model_list
    preferred = [m for m in GEMINI_PREFERRED if m in available or m == os.environ.get("GEMINI_MODEL", "").strip()]
    others = sorted((m for m in available if m not in preferred), key=_model_sort_key)
    _model_list = (preferred + others)[:5] or GEMINI_PREFERRED
    print(f"  Gemini models: {', '.join(_model_list)}")
    return _model_list


def gemini_generate(prompt, json_mode=True, temperature=0.2):
    """Call Gemini. A model that is missing (404), overloaded (429/5xx) or slow
    falls through to the next one from gemini_models()."""
    global _working_model
    models = ([_working_model] if _working_model else []) + [m for m in gemini_models() if m != _working_model]
    models = [m for m in models if m not in _struggling] + [m for m in models if m in _struggling]
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": temperature}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    errors = []
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(2):
            try:
                r = requests.post(url, json=body, headers={"x-goog-api-key": GEMINI_KEY}, timeout=GEMINI_TIMEOUT)
            except requests.RequestException as e:
                errors.append(f"{model}: {type(e).__name__}")
                _struggling.add(model)
                if _working_model == model:
                    _working_model = None
                break  # slow/unreachable: move on to the next model
            if r.status_code == 200:
                data = r.json()
                try:
                    text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                except (KeyError, IndexError):
                    errors.append(f"{model}: empty response")
                    break
                _working_model = model
                return text
            errors.append(f"{model}: {r.status_code}")
            if r.status_code in (429, 500, 503):
                if attempt == 0:
                    time.sleep(5)
                    continue
                _struggling.add(model)
                if _working_model == model:
                    _working_model = None
            if r.status_code in (400, 401, 403):
                raise RuntimeError(f"Gemini {r.status_code}: {r.text[:200]}")  # bad key: no point retrying
            break
    raise RuntimeError("All Gemini models failed: " + "; ".join(errors))


def parse_json_response(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def fallback_analysis(it, reason):
    it.update(impact=it.get("impact") or "🟡 Medium", why=it.get("why") or reason, effect=it.get("effect") or "",
              summary_short=it.get("summary_short") or it.get("summary", "")[:160],
              category=it.get("category") or "News", ai_analyzed=False)


def analyze_with_ai(items, cache):
    """cache: {article_id: previous item dict}. Only new articles hit the API."""
    pending = []
    for it in items:
        prev = cache.get(it["id"])
        if prev and prev.get("ai_analyzed"):
            for f in AI_FIELDS:
                it[f] = prev.get(f)
            it["ai_analyzed"] = True
        else:
            pending.append(it)

    if not items:
        return items
    if not GEMINI_KEY:
        for it in pending:
            fallback_analysis(it, "AI analysis off — add the GEMINI_API_KEY secret to enable it.")
        return items

    print(f"  {len(items) - len(pending)} cached, {len(pending)} new to analyze")
    to_analyze = pending[:AI_MAX_NEW_ITEMS]
    started = time.monotonic()
    for start in range(0, len(to_analyze), GEMINI_BATCH):
        batch = to_analyze[start:start + GEMINI_BATCH]
        if time.monotonic() - started > AI_TIME_BUDGET:
            print(f"  … time budget reached, {len(to_analyze) - start} items deferred to next run")
            for it in to_analyze[start:]:
                fallback_analysis(it, "AI analysis pending — will retry next run.")
            break
        payload = [{"id": n, "title": i["title"], "sector": i["sector"], "summary": i["summary"][:300]}
                   for n, i in enumerate(batch)]
        prompt = f"""You are a news analyst. Analyze each of these {len(payload)} news items.
Return ONLY a JSON array with one object per item, each with exactly these keys:
- "id": the same integer id as the input item
- "impact": "High", "Medium" or "Low" (how many people / how much money / how lasting the consequences are)
- "why": why it matters, max 20 words
- "effect": who or what it affects and how, max 20 words
- "summary_short": a 1-2 sentence neutral summary
- "category": a specific 1-3 word category (e.g. "Market Crash", "AI Breakthrough", "Geopolitical Tension")
- "war": true if the story is about armed conflict, military action, attacks, or war/ceasefire diplomacy; otherwise false
- "trump": true if Donald Trump or his administration is a main subject of the story; otherwise false

News items: {json.dumps(payload, ensure_ascii=False)}"""
        try:
            analyses = parse_json_response(gemini_generate(prompt))
            by_id = {}
            for a in analyses if isinstance(analyses, list) else []:
                try:
                    by_id[int(a.get("id"))] = a
                except (TypeError, ValueError):
                    continue
            for n, it in enumerate(batch):
                a = by_id.get(n)
                if not a:
                    fallback_analysis(it, "AI analysis pending — will retry next run.")
                    continue
                it.update(impact=normalize_impact(a.get("impact")), why=str(a.get("why", ""))[:200],
                          effect=str(a.get("effect", ""))[:200],
                          summary_short=str(a.get("summary_short", ""))[:400] or it["summary"][:160],
                          category=str(a.get("category", "News"))[:40] or "News", ai_analyzed=True,
                          ai_war=a.get("war") if isinstance(a.get("war"), bool) else None,
                          ai_trump=a.get("trump") if isinstance(a.get("trump"), bool) else None)
            print(f"  ✓ Batch {start // GEMINI_BATCH + 1}: analyzed {len(by_id)}/{len(batch)} ({_working_model})")
        except Exception as e:
            print(f"  ✗ AI error: {e}")
            for it in batch:
                fallback_analysis(it, "AI analysis pending — will retry next run.")
    for it in pending[AI_MAX_NEW_ITEMS:]:
        fallback_analysis(it, "AI analysis pending — will retry next run.")
    return items


# ========== SNAPSHOTS & HISTORY ==========
def save_snapshot(data):
    HISTORY_DIR.mkdir(exist_ok=True)
    stamp = get_ist_time().strftime("%Y-%m-%d_%H-%M-%S")
    with open(HISTORY_DIR / f"news_{stamp}.json", "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    snapshots = sorted(HISTORY_DIR.glob("news_*.json"))
    for old in snapshots[:-MAX_SNAPSHOTS]:
        old.unlink()


def build_history_index():
    """Summarize every snapshot so the dashboard can chart impact/sentiment over time."""
    points = []
    for path in sorted(HISTORY_DIR.glob("news_*.json")):
        try:
            with open(path) as f:
                d = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        its = d.get("items", [])
        if not its:
            continue
        imp = defaultdict(int)
        sectors = defaultdict(int)
        for i in its:
            imp[normalize_impact(i.get("impact")).split()[-1]] += 1
            sectors[i.get("sector", "Unknown")] += 1
        scores = [i.get("sentiment_score") or 0 for i in its]
        points.append({
            "time": path.stem.replace("news_", ""),
            "count": len(its),
            "high": imp["High"], "medium": imp["Medium"], "low": imp["Low"],
            "avg_sentiment": round(sum(scores) / len(scores), 4),
            "positive": sum(1 for s in scores if s > 0.1),
            "negative": sum(1 for s in scores if s < -0.1),
            "sectors": dict(sectors),
        })
    with open(HISTORY_INDEX_FILE, "w") as f:
        json.dump({"generated": utc_now_iso(), "points": points}, f, indent=1)
    return points


BRIEF_MAX_AGE_MIN = 55


def load_previous_brief():
    try:
        with open(NEWS_FILE) as f:
            return json.load(f).get("brief") or {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def generate_brief(items, previous):
    """'Today in 60 seconds': an AI summary of the biggest events, refreshed about once an hour."""
    if previous.get("generated"):
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(previous["generated"])).total_seconds() / 60
            if age < BRIEF_MAX_AGE_MIN:
                ids = {i["id"] for i in items}
                if all(p.get("story_id") in ids for p in previous.get("points", [])):
                    return previous
        except ValueError:
            pass
    if not GEMINI_KEY:
        return previous or {}
    rank = {"🔴": 0, "🟡": 1, "🟢": 2}
    top = sorted([i for i in items if i.get("primary", True) and i.get("ai_analyzed")],
                 key=lambda i: (rank.get((i.get("impact") or "🟡")[0], 1), -len(i.get("coverage", []))))[:30]
    if len(top) < 5:
        return previous or {}
    payload = [{"id": n, "title": i["title"], "section": i["sector"], "why": i.get("why", ""),
                "outlets": 1 + len(i.get("coverage", []))} for n, i in enumerate(top)]
    prompt = f"""You write a 60-second world news briefing for a busy reader.
From these stories, pick the 5 most important for the world right now (prefer stories covered by more outlets,
and spread across regions/topics). Return ONLY JSON:
{{"headline": "one punchy line (max 12 words) capturing today's biggest theme",
  "points": [{{"id": <input id>, "text": "one plain-English sentence, max 28 words, saying what happened and why it matters"}}]}}

Stories: {json.dumps(payload, ensure_ascii=False)}"""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", gemini_generate(prompt, temperature=0.3).strip()))
        points = []
        for p in data.get("points", [])[:5]:
            n = int(p.get("id", -1))
            if 0 <= n < len(top) and p.get("text"):
                points.append({"text": str(p["text"])[:300], "sector": top[n]["sector"], "story_id": top[n]["id"]})
        if len(points) >= 3:
            print(f"  ✓ Brief written ({len(points)} points)")
            return {"generated": utc_now_iso(), "headline": str(data.get("headline", ""))[:140], "points": points}
    except Exception as e:
        print(f"  ✗ Brief error: {e}")
    return previous or {}


def load_previous_items():
    try:
        with open(NEWS_FILE) as f:
            return {i["id"]: i for i in json.load(f).get("items", []) if i.get("id")}
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        return {}


# ========== MAIN ==========
def main():
    print("[News Agent] Starting update cycle...")
    init_db()
    load_health()
    cache = load_previous_items()
    seen = set()

    print("[Fetch] RSS feeds...")
    rss_items = fetch_items(seen)
    print(f"  ✓ Got {len(rss_items)} RSS items")

    print("[Fetch] Reddit...")
    reddit_items = fetch_reddit_items(seen)
    print(f"  ✓ Got {len(reddit_items)} Reddit items")

    print("[Fetch] Social sources...")
    social_items = fetch_social_items(seen)
    print(f"  ✓ Got {len(social_items)} social items")

    print("[Fetch] War and Donald Trump searches...")
    topic_items = fetch_topic_items(seen)
    print(f"  ✓ Got {len(topic_items)} topic items")

    items = rss_items + reddit_items + social_items + topic_items
    save_health()

    if not items and cache:
        print("[Abort] No items fetched (network problem?) — keeping previous news.json")
        return

    print("[Process] Detecting near-duplicate stories...")
    pairs = find_similar_articles(items)
    attach_related(items, pairs)
    print(f"  ✓ Found {len(pairs)} similar-story pairs")

    print("[Process] Detecting trends...")
    trends = detect_trends(items)
    print(f"  ✓ Top {len(trends)} trends detected")

    print("[AI] Analyzing impact with Gemini...")
    items = analyze_with_ai(items, cache)

    tag_topics(items)
    print(f"  ✓ Tagged {sum('War' in i['topics'] for i in items)} war and "
          f"{sum('Donald Trump' in i['topics'] for i in items)} Donald Trump stories")
    trump_since, trump_archive = update_trump_archive(items)
    print(f"  ✓ Trump archive: {len(trump_archive)} stories since {trump_since[:10]}")

    print("[Process] Grouping stories about the same event...")
    events = cluster_events(items)
    print(f"  ✓ {events} events covered by several outlets "
          f"({sum(1 for i in items if not i['primary'])} stories folded in)")

    print("[AI] Writing the 60-second brief...")
    brief = generate_brief(items, load_previous_brief())

    print("[Fact-check] Flagging sensitive claims...")
    items = fact_checker.flag_disputed_claims(items, cache)
    fact_report = fact_checker.generate_fact_check_report(items)
    with open("fact_check_report.json", "w") as f:
        json.dump(fact_report, f, indent=2, ensure_ascii=False)
    print(f"  ✓ {fact_report['disputed_articles']} items flagged")

    if TRANSLATE_LANGS and GEMINI_KEY:
        print(f"[Translate] {', '.join(TRANSLATE_LANGS)}...")
        items = translator.translate_articles(items, TRANSLATE_LANGS, cache, gemini_generate)

    print("[DB] Saving to history database...")
    save_to_db(items)

    sector_order = {s: n for n, s in enumerate(SECTORS)}
    items.sort(key=lambda i: ({"🔴": 0, "🟡": 1, "🟢": 2}.get((i.get("impact") or "🟡")[0], 1),
                              sector_order.get(i["sector"], 99)))

    ist_time = get_ist_time()
    quiz = news_quiz.generate_quiz(items, 5)
    output = {
        "updated": ist_time.strftime("%Y-%m-%d %H:%M IST"),
        "updated_iso": utc_now_iso(),
        "count": len(items),
        "ai_model": _working_model if GEMINI_KEY else None,
        "translations": TRANSLATE_LANGS if GEMINI_KEY else [],
        "sectors": [s for s in SECTORS][:1] + TOPIC_SECTIONS + [s for s in SECTORS][1:],
        "trump_since": trump_since,
        "stats": {
            "rss": sum(1 for i in rss_items if i["source"] == "rss"),
            "google_news": sum(1 for i in rss_items if i["source"] == "google_news"),
            "reddit": len(reddit_items),
            "social": len(social_items),
            "topic_search": len(topic_items),
            "duplicates_found": len(pairs),
            "multi_source_events": events,
            "with_image": sum(1 for i in items if i.get("image")),
            "trends_detected": len(trends),
            "ai_analyzed": sum(1 for i in items if i.get("ai_analyzed")),
            "fact_check_flags": fact_report["disputed_articles"],
        },
        "trends": trends,
        "source_health": health_list(),
        "quiz": quiz,
        "brief": brief,
        # older Donald Trump stories (up to 30 days) that are no longer in the live feeds
        "trump_archive": [e for e in trump_archive if e["id"] not in {i["id"] for i in items}],
        "items": items,
    }

    with open(NEWS_FILE, "w") as f:
        json.dump(output, f, indent=1, ensure_ascii=False)
    news_quiz.save_quiz(quiz)
    save_snapshot({k: v for k, v in output.items() if k != "trump_archive"})
    points = build_history_index()
    pathlib.Path(".nojekyll").touch()

    print("[Email] Checking digest schedule...")
    email_digest.maybe_send_digest(items)

    print(f"[Complete] ✓ Updated news.json with {len(items)} items")
    print(f"[Complete] ✓ {len(points)} snapshots in history/")
    print(f"[Complete] ✓ Timestamp: {ist_time.strftime('%Y-%m-%d %H:%M:%S IST')}")


if __name__ == "__main__":
    main()
