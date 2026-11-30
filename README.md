# News Agent - AI-Powered News Aggregator

An intelligent news aggregation system that fetches, analyzes, and visualizes news from multiple sources using AI and machine learning.

## 🌟 Features

### Data Collection
- **50+ feeds across 14 sections** (world regions, markets, tech, crypto, science, health, sports, entertainment) plus Google News, which pulls from thousands of publishers
- **Reddit Integration** - Captures rising posts from relevant subreddits before mainstream media (30-60 min faster)
- **Social Sources** - Hacker News, Product Hunt trending
- **Automatic Updates** - Runs 3 times a day (about 8 am, 2 pm and 8 pm IST) via GitHub Actions

### AI-Powered Analysis
- **Today in 60 Seconds** - An AI-written briefing of the five biggest events, refreshed about hourly
- **Impact Scoring** - Uses Google Gemini API to classify articles as High/Medium/Low impact (results are cached per article, so only new stories use API quota)
- **Sentiment Analysis** - Detects positive, neutral, and negative tones with confidence scores
- **Auto-Summarization** - Generates concise summaries and categorized insights
- **Keyword Extraction** - Identifies key topics from each article

### Smart Deduplication
- **Semantic Similarity Detection** - Uses TF-IDF vectorization to find near-duplicate stories
- **Content Hashing** - Prevents exact duplicate entries
- **One Card per Event** - Stories about the same event from different outlets are grouped into one card with an "Also covered by" list
- **Story Photos** - Images pulled from each feed (media tags, enclosures or inline images); events without one borrow a photo from another outlet
- **Fresh Only** - Entries older than 7 days are skipped

### Trend Detection
- **Trending Keywords** - Real-time trending topic extraction
- **Multi-sector Trends** - Shows which keywords span multiple news categories
- **Frequency Analysis** - Tracks keyword momentum over time

### Historical Tracking
- **Time-series Database** - SQLite stores all articles with analysis metadata (local runs)
- **Snapshot Archive** - Timestamped JSON snapshots in `/history/` (keeps last 100)
- **Historical Analytics** - History tab charts how impact/sentiment evolve across snapshots

### Source Health Monitoring
- **Reliability Tracking** - Monitors success/failure rates for each RSS feed
- **Automatic Alerts** - Logs when sources become unavailable
- **Health Dashboard** - Visual indicator of source reliability

### Interactive Dashboard
- **Live Earth** - A spinning 3D Earth (NASA Blue Marble) with live day and night (the sun's real position; city lights on the night side), and a dot for every country in the news: red, pulsing dots are conflicts. Tap a dot or a hotspot to fly there and read its stories
- **Connection Arcs** - Animated arcs between countries named in the same story (red for conflict); hover an arc to see the stories
- **Live Earthquakes & Space Station** - M4.5+ earthquakes from the USGS (refreshed every 10 minutes) pulse on the globe, and the International Space Station moves along its real orbit (wheretheiss.at, every 5 seconds)
- **War** - Armed conflict and ceasefire news from every region, with a conflict map and a list of active zones
- **Donald Trump** - A day-by-day timeline of the last 30 days, with filters for war & peace, economy, courts, immigration, politics and world leaders
- **Neon UI** - Animated aurora backdrop, breaking-news ticker, lead story + bento grid, glass cards, dark/light themes
- **Advanced Filtering** - By sector, source, impact, sentiment, and free text search
- **Analytics Dashboard** - Charts for impact distribution, sentiment analysis, sector breakdown, source breakdown
- **For You** - Learns your favourite sectors/topics from the stories you open (stored in your browser)
- **Daily Quiz** - Trivia generated from the day's headlines
- **Fact-check Flags** - Highlights stories on misinformation-prone topics, with Google Fact Check results when a key is set
- **Translations** - Optional headline translations with a language picker
- **Email Digest** - Optional daily/weekly digest to subscribers
- **Real-time Refresh** - Auto-updates every minute
- **Responsive Design** - Mobile-friendly interface


## 🚀 Quick Start

### Prerequisites
- Python 3.12+
- GitHub account with Actions enabled
- Google Gemini API key (free tier available at https://makersuite.google.com/app/apikey)

### Setup

1. **Clone or Fork the Repository**
   ```bash
   git clone https://github.com/wvub/news-agent.git
   cd news-agent
   ```

2. **Add Gemini API Secret**
   - Go to your repo Settings → Secrets and variables → Actions
   - Add `GEMINI_API_KEY` with your API key from https://aistudio.google.com/apikey
   - Optional features (Reddit OAuth, fact-check API, translations, email digest) are configured in [CONFIG.md](CONFIG.md)

3. **Enable GitHub Pages**
   - Go to Settings → Pages
   - Source: Deploy from a branch
   - Branch: `main` / folder: `/ (root)`

4. **Run Locally (Optional)**
   ```bash
   pip install -r requirements.txt
   export GEMINI_API_KEY="your-key-here"
   python news_agent.py
   ```

5. **Access Your News Dashboard**
   - Visit `https://<your-username>.github.io/news-agent/`
   - Updates 3 times a day automatically

## 📊 Data Structure

### `news.json` (Main Feed)
```json
{
  "updated": "2026-09-12 12:30 UTC",
  "count": 150,
  "stats": {
    "rss": 50,
    "reddit": 40,
    "social": 10,
    "duplicates_found": 5,
    "trends_detected": 12
  },
  "trends": [
    {
      "keyword": "AI",
      "frequency": 25,
      "sectors": ["Tech/AI", "Markets"],
      "article_count": 15,
      "articles": ["hash123"]
    }
  ],
  "source_health": [...],
  "items": [
    {
      "id": "hash123",
      "title": "Article Title",
      "sector": "Tech/AI",
      "source": "rss",
      "impact": "🔴 High",
      "why": "Affects millions of developers",
      "effect": "Tech sector: recruitment, hiring practices",
      "sentiment_label": "Positive 😊",
      "sentiment_score": 0.72,
      "keywords": ["AI", "regulation", "policy"],
      "summary_short": "New AI regulation announced..."
    }
  ]
}
```

### `news_history.db` (SQLite Database)
Stores full article history with:
- Sentiment analysis results
- Impact scores
- Keywords
- Timestamps
- Source reliability metrics

### `/history/` Directory
Timestamped snapshots: `news_2026-09-12_12-30-45.json`
- Keeps last 100 snapshots (about a month at 3 updates a day)
- Enables time-series analysis and trend tracking

## 📈 Analytics Available

1. **Impact Distribution** - Doughnut chart of High/Medium/Low stories
2. **Sentiment Analysis** - Bar chart of positive/neutral/negative articles
3. **Sector Breakdown** - Articles per news category
4. **Source Distribution** - Pie chart showing contribution by source
5. **Trend Timeline** - Top keywords with mention frequency
6. **Source Health** - Success/failure rates for each feed

## 🔧 Configuration

Edit `news_agent.py` to customize:

```python
SECTORS = {
    "World": [...],        # Add/remove RSS feeds
    "Markets": [...],
    # etc.
}

REDDIT_SUBS = {...}       # Add subreddits to monitor

MAX_PER_SECTOR = 12       # Articles per sector
MAX_PER_FEED = 4          # Cap per feed so every source in a sector is represented
REDDIT_MIN_SCORE = 20     # Min Reddit score to include
```

## 🌐 Supported News Sectors

- **World** - BBC, Al Jazeera, NPR, Google News World
- **Regions** - India (NDTV, The Hindu, Indian Express), Asia (BBC Asia, SCMP, CNA), Europe (BBC Europe, DW, France 24), America (NPR, CBC, BBC Latin America), Africa (BBC Africa, AllAfrica, Premium Times), Middle East (BBC, Middle East Eye, Times of Israel), each also with that region's Google News edition
- **Markets** - MarketWatch, CNBC, Bloomberg, Google News Business
- **Tech/AI** - TechCrunch, The Verge, Ars Technica, Google News Technology, Hacker News, Product Hunt
- **Crypto** - CoinDesk, Cointelegraph, Decrypt
- **Science** - ScienceDaily, Space.com, Nature, Phys.org
- **Health** - WHO, STAT, ScienceDaily Health, Google News Health
- **Sports** - BBC Sport, ESPN, Google News Sports
- **Entertainment** - BBC Entertainment, Variety, Google News Entertainment
- **Video** - YouTube channels of Al Jazeera, DW News and BBC News
- **Reddit** - rising posts (needs Reddit API keys, see CONFIG.md)

X/Twitter and Instagram aren't included: neither offers a free API for reading posts.

## 🔐 Privacy & Security

- All news data is **public** (hosted on GitHub Pages)
- Gemini API key stored in **GitHub Secrets** (not in code)
- No user data collected or stored
- Open source — audit the code yourself

## 📚 Use Cases

- **Investment Research** - Track market/crypto trends in real-time
- **Competitive Intelligence** - Monitor competitor mentions
- **Risk Management** - Identify emerging threats early
- **Content Curation** - Auto-generated news digest for your website
- **Academic Research** - Historical database of tagged articles
- **AI Training Data** - Labeled dataset of news with sentiment/impact

## 🛠️ Troubleshooting

### Workflow not updating
- Check GitHub Actions under "Actions" tab
- Verify `GEMINI_API_KEY` secret is set
- Check for Python or dependency errors in workflow logs

### No impact analysis showing
- Ensure `GEMINI_API_KEY` is valid and has quota remaining
- Check the workflow log for `AI error` lines; if a model is retired, set the `GEMINI_MODEL` variable to a current one

### No Reddit posts
- Reddit blocks most anonymous requests from GitHub's servers. Add `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` (see CONFIG.md)

### Dashboard not loading
- Wait 5 minutes after first setup (for workflow to run)
- Clear browser cache
- Verify GitHub Pages is enabled

### A source shows as Failing
- The Source Health tab shows the last error; replace dead feed URLs in `SECTORS` in `news_agent.py`

## 📈 Performance Stats

- **Fetch Time**: ~30 seconds (30+ RSS feeds + Reddit)
- **Analysis Time**: ~20 seconds (Gemini API calls)
- **Total Run Time**: ~2 minutes per update
- **Data Size**: ~5-10 MB per 24 hours (100 snapshots)
- **API Costs**: Free (Gemini free tier, GitHub Actions free for public repos)

## 🎓 Learning Resources

- [Feedparser Docs](https://pythonhosted.org/feedparser/)
- [Google Gemini API](https://ai.google.dev/)
- [GitHub Actions Documentation](https://docs.github.com/en/actions)
- [GitHub Pages Setup](https://docs.github.com/en/pages/getting-started-with-github-pages)

## 📝 License

MIT License - Use freely for personal or commercial projects

## 🤝 Contributing

Contributions welcome! Ideas:
- Add more RSS feeds
- Integrate new data sources (Twitter API, news APIs, etc.)
- Improve sentiment analysis
- Add email digest functionality
- Create mobile app
- Build recommendation engine

## 📞 Support

Open an issue on GitHub for bugs, feature requests, or questions!

---

**Made with ❤️ by Armaan**
