#!/usr/bin/env python3
"""Daily GitHub Profile Discovery Hub updater for cktiwari20.

Uses only the Python 3 standard library to fetch:
  1. Trending new AI repositories on GitHub
  2. Latest AI news (Hugging Face, TechCrunch AI, The Verge AI)
  3. Cool new sites & web apps (Show HN, Product Hunt, rising GitHub web apps)
  4. New games (Steam New Releases, FreeToGame new releases, rising GitHub games)
  5. Latest gaming news (PC Gamer, Rock Paper Shotgun, IGN)

Renders a clean, scannable README.md with graceful fallbacks if any source fails.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Callable

USER_AGENT = "Mozilla/5.0 (compatible; cktiwari20-DiscoveryHub/1.0; +https://github.com/cktiwari20)"
TIMEOUT_SECONDS = 15

AI_NEWS_FEEDS = [
    ("Hugging Face", "https://huggingface.co/blog/feed.xml"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
]

SITE_LAUNCH_FEEDS = [
    ("Product Hunt", "https://www.producthunt.com/feed"),
]

GAME_NEWS_FEEDS = [
    ("PC Gamer", "https://www.pcgamer.com/rss/"),
    ("Rock Paper Shotgun", "https://www.rockpapershotgun.com/feed"),
    ("IGN", "https://feeds.feedburner.com/ign/games-all"),
]

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_SHOW_HN_RE = re.compile(r"^Show HN:\s*", re.IGNORECASE)

Fetcher = Callable[[str, dict[str, str] | None], bytes]


def default_fetcher(url: str, headers: dict[str, str] | None = None) -> bytes:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        return resp.read()


def sanitize_md(text: str | None, max_len: int = 120) -> str:
    """Clean text so it safely renders inside Markdown links and tables."""
    if not text:
        return ""
    cleaned = html.unescape(str(text))
    cleaned = _HTML_TAG_RE.sub("", cleaned)
    cleaned = cleaned.replace("[", "(").replace("]", ")").replace("|", "/")
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    if max_len > 3 and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def parse_rss_or_atom(xml_bytes: bytes, source: str, limit: int = 5) -> list[dict]:
    """Parse RSS 2.0 or Atom XML bytes into a normalized list of feed items."""
    if not xml_bytes:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []

    items: list[dict] = []
    root_name = _local_name(root.tag).lower()

    if root_name == "feed":
        # Atom feed
        for entry in root:
            if _local_name(entry.tag).lower() != "entry":
                continue
            title = ""
            url = ""
            fallback_url = ""
            for child in entry:
                cname = _local_name(child.tag).lower()
                if cname == "title" and child.text:
                    title = sanitize_md(child.text, max_len=110)
                elif cname == "link":
                    href = (child.attrib.get("href") or "").strip()
                    rel = (child.attrib.get("rel") or "alternate").strip().lower()
                    if href and rel == "alternate" and not url:
                        url = href
                    elif href and not fallback_url:
                        fallback_url = href
            final_url = url or fallback_url
            if title and final_url.startswith(("http://", "https://")):
                items.append({"title": title, "url": final_url, "source": source})
                if len(items) >= limit:
                    break
    else:
        # RSS 2.0 / RDF
        for elem in root.iter():
            if _local_name(elem.tag).lower() != "item":
                continue
            title = ""
            url = ""
            for child in elem:
                cname = _local_name(child.tag).lower()
                if cname == "title" and child.text:
                    title = sanitize_md(child.text, max_len=110)
                elif cname == "link" and child.text:
                    url = child.text.strip()
            if title and url.startswith(("http://", "https://")):
                items.append({"title": title, "url": url, "source": source})
                if len(items) >= limit:
                    break

    return items


def fetch_multi_rss(
    feeds: list[tuple[str, str]],
    per_feed: int = 3,
    total_limit: int = 6,
    fetcher: Fetcher = default_fetcher,
) -> list[dict]:
    """Fetch multiple RSS/Atom feeds with error isolation, deduplication, and interleaving."""
    buckets: list[list[dict]] = []
    for source, url in feeds:
        try:
            raw = fetcher(url, None)
            parsed = parse_rss_or_atom(raw, source=source, limit=per_feed)
            if parsed:
                buckets.append(parsed)
        except Exception:
            continue

    merged: list[dict] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    cursors = [0] * len(buckets)

    while len(merged) < total_limit:
        progressed = False
        for b_idx, bucket in enumerate(buckets):
            while cursors[b_idx] < len(bucket):
                item = bucket[cursors[b_idx]]
                cursors[b_idx] += 1
                norm_url = item["url"].rstrip("/").lower()
                norm_title = item["title"].lower()
                if norm_url in seen_urls or norm_title in seen_titles:
                    continue
                seen_urls.add(norm_url)
                seen_titles.add(norm_title)
                merged.append(item)
                progressed = True
                break
            if len(merged) >= total_limit:
                return merged
        if not progressed:
            break

    return merged


def fetch_github_repos(
    query: str,
    limit: int = 6,
    require_homepage: bool = False,
    token: str | None = None,
    fetcher: Fetcher = default_fetcher,
) -> list[dict]:
    """Query GitHub Search API for rising repositories."""
    per_page = min(30, max(limit * 3, 10))
    params = urllib.parse.urlencode(
        {
            "q": query,
            "sort": "stars",
            "order": "desc",
            "per_page": str(per_page),
        }
    )
    url = f"https://api.github.com/search/repositories?{params}"
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        raw = fetcher(url, headers)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return []

    repos: list[dict] = []
    seen: set[str] = set()
    for item in data.get("items", []):
        full_name = (item.get("full_name") or "").strip()
        html_url = (item.get("html_url") or "").strip()
        homepage = (item.get("homepage") or "").strip()
        if homepage and not homepage.startswith(("http://", "https://")):
            homepage = ""
        if not full_name or not html_url or full_name in seen:
            continue
        if require_homepage and not homepage:
            continue
        seen.add(full_name)
        repos.append(
            {
                "name": full_name,
                "url": html_url,
                "homepage": homepage,
                "stars": int(item.get("stargazers_count") or 0),
                "language": sanitize_md(item.get("language") or "—", max_len=24),
                "description": sanitize_md(item.get("description") or "No description yet.", max_len=115),
            }
        )
        if len(repos) >= limit:
            break
    return repos


def fetch_hn_show_sites(limit: int = 6, fetcher: Fetcher = default_fetcher) -> list[dict]:
    """Fetch recent popular Show HN launches with live URLs."""
    url = (
        "https://hn.algolia.com/api/v1/search_by_date"
        "?tags=show_hn&numericFilters=points>20&hitsPerPage=25"
    )
    try:
        raw = fetcher(url, None)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return []

    web_results: list[dict] = []
    other_results: list[dict] = []
    seen_urls: set[str] = set()
    for hit in data.get("hits", []):
        item_url = (hit.get("url") or "").strip()
        if not item_url.startswith(("http://", "https://")):
            continue
        norm_url = item_url.rstrip("/").lower()
        if norm_url in seen_urls:
            continue
        raw_title = _SHOW_HN_RE.sub("", hit.get("title") or "")
        title = sanitize_md(raw_title, max_len=105)
        if not title:
            continue
        points = int(hit.get("points") or 0)
        seen_urls.add(norm_url)
        entry = {
            "title": title,
            "url": item_url,
            "points": points,
            "meta": f"Show HN • {points} pts",
        }
        host = urllib.parse.urlparse(item_url).netloc.lower()
        if host.endswith("github.com"):
            other_results.append(entry)
        else:
            web_results.append(entry)
    return (web_results + other_results)[:limit]


def fetch_steam_new_releases(limit: int = 4, fetcher: Fetcher = default_fetcher) -> list[dict]:
    """Fetch fresh Steam new releases from Steam's public store API."""
    url = "https://store.steampowered.com/api/featuredcategories/"
    try:
        raw = fetcher(url, None)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return []

    games: list[dict] = []
    seen_ids: set[int] = set()
    for item in data.get("new_releases", {}).get("items", []):
        app_id = item.get("id")
        name = sanitize_md(item.get("name"), max_len=90)
        if not app_id or not name or app_id in seen_ids:
            continue
        seen_ids.add(app_id)
        final_price = int(item.get("final_price") or 0)
        discount = int(item.get("discount_percent") or 0)
        if final_price <= 0:
            price_str = "Free"
        else:
            dollars = final_price / 100.0
            price_str = f"${dollars:.2f}"
            if discount > 0:
                price_str = f"{price_str} (-{discount}%)"
        games.append(
            {
                "title": name,
                "url": f"https://store.steampowered.com/app/{app_id}/",
                "meta": f"{price_str} • Steam",
            }
        )
        if len(games) >= limit:
            break
    return games


def fetch_freetogame_new(limit: int = 4, fetcher: Fetcher = default_fetcher) -> list[dict]:
    """Fetch newest free-to-play PC and browser games."""
    url = "https://www.freetogame.com/api/games?sort-by=release-date"
    try:
        raw = fetcher(url, None)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return []

    if not isinstance(data, list):
        return []

    games: list[dict] = []
    seen: set[str] = set()
    for item in data:
        title = sanitize_md(item.get("title"), max_len=90)
        game_url = (item.get("freetogame_profile_url") or item.get("game_url") or "").strip()
        if not title or not game_url.startswith(("http://", "https://")):
            continue
        if title.lower() in seen:
            continue
        seen.add(title.lower())
        genre = sanitize_md(item.get("genre") or "Game", max_len=30)
        platform = sanitize_md(item.get("platform") or "PC/Web", max_len=30)
        games.append(
            {
                "title": title,
                "url": game_url,
                "meta": f"Free • {genre} • {platform}",
            }
        )
        if len(games) >= limit:
            break
    return games


def _fmt_stars(count: int) -> str:
    if count >= 1000:
        return f"{count / 1000:.1f}k"
    return str(count)


def _render_repo_table(repos: list[dict], fallback_url: str, show_homepage: bool = False) -> str:
    if not repos:
        return f"_Feed temporarily unavailable — [browse live on GitHub]({fallback_url})._"
    if show_homepage:
        lines = [
            "| Project | Live Site | Stars | What it is |",
            "| :--- | :--- | :---: | :--- |",
        ]
        for r in repos:
            site_cell = f"[Visit]({r['homepage']})" if r.get("homepage") else "—"
            lines.append(
                f"| [**{r['name']}**]({r['url']}) | {site_cell} | ⭐ {_fmt_stars(r['stars'])} | {r['description']} |"
            )
        return "\n".join(lines)

    lines = [
        "| Project | Stars | Language | What it is |",
        "| :--- | :---: | :---: | :--- |",
    ]
    for r in repos:
        lines.append(
            f"| [**{r['name']}**]({r['url']}) | ⭐ {_fmt_stars(r['stars'])} | `{r['language']}` | {r['description']} |"
        )
    return "\n".join(lines)


def _render_bullet_feed(items: list[dict], fallback_url: str, meta_key: str = "source") -> str:
    if not items:
        return f"_Feed temporarily unavailable — [explore live links here]({fallback_url})._"
    lines = []
    for item in items:
        meta = item.get(meta_key) or ""
        suffix = f" — _{meta}_" if meta else ""
        lines.append(f"- [**{item['title']}**]({item['url']}){suffix}")
    return "\n".join(lines)


def render_readme(sections: dict, updated_utc: dt.datetime) -> str:
    """Render the full GitHub Profile Discovery Hub README."""
    ist = updated_utc.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    date_str = updated_utc.strftime("%Y-%m-%d")
    ist_str = ist.strftime("%b %d, %Y · %I:%M %p IST")

    ai_repos_md = _render_repo_table(
        sections.get("ai_repos", []),
        fallback_url="https://github.com/topics/artificial-intelligence?o=desc&s=updated",
    )
    ai_news_md = _render_bullet_feed(
        sections.get("ai_news", []),
        fallback_url="https://huggingface.co/blog",
        meta_key="source",
    )
    new_sites_md = _render_bullet_feed(
        sections.get("new_sites", []),
        fallback_url="https://news.ycombinator.com/show",
        meta_key="meta",
    )
    site_repos_md = _render_repo_table(
        sections.get("site_repos", []),
        fallback_url="https://github.com/topics/web-app?o=desc&s=stars",
        show_homepage=True,
    )
    new_games_md = _render_bullet_feed(
        sections.get("new_games", []),
        fallback_url="https://store.steampowered.com/explore/new/",
        meta_key="meta",
    )
    game_repos_md = _render_repo_table(
        sections.get("game_repos", []),
        fallback_url="https://github.com/topics/game?o=desc&s=updated",
    )
    game_news_md = _render_bullet_feed(
        sections.get("game_news", []),
        fallback_url="https://www.pcgamer.com/news/",
        meta_key="source",
    )

    return f"""# 👋 Hey, I'm cktiwari20 — Daily Discovery Hub

> **Auto-updated every morning** with fresh **AI projects & news**, **cool new sites**, and **new games & gaming news** so there's always something new to explore on GitHub.
>
> 🕒 Last refreshed: **{ist_str}** (`{date_str}`) · [🔄 Refresh manually](https://github.com/cktiwari20/cktiwari20/actions/workflows/update-readme.yml)

**Jump to:** [🤖 New AI](#-new-ai-projects-on-github) · [📰 AI News](#-latest-ai-news) · [🌐 New Sites](#-cool-new-sites--web-apps) · [🎮 New Games](#-new-games-to-try) · [🕹️ Gaming News](#%EF%B8%8F-latest-gaming-news) · [⚡ Train GitHub Feed](#-explore-more--train-your-github-feed)

---

## 🤖 New AI Projects on GitHub
_Fast-rising AI tools, agents, and open-source models created in the last 30 days:_

{ai_repos_md}

---

## 📰 Latest AI News
_Fresh headlines from Hugging Face, TechCrunch AI, and The Verge AI:_

{ai_news_md}

---

## 🌐 Cool New Sites & Web Apps
_Fresh launches from Show HN & Product Hunt:_

{new_sites_md}

### Rising Open-Source Web Apps with Live Sites
{site_repos_md}

---

## 🎮 New Games to Try
_Latest releases from Steam & Free-to-Play (PC & Browser):_

{new_games_md}

### Rising Open-Source & Indie Games on GitHub
{game_repos_md}

---

## 🕹️ Latest Gaming News
_Fresh stories from PC Gamer, Rock Paper Shotgun, and IGN:_

{game_news_md}

---

## ⚡ Explore More & Train Your GitHub Feed

GitHub's **Home ("For you")** feed recommends new repos based on the **Topics**, **Repos**, and **Organizations** you star and follow. Click a few below to teach GitHub what you want to see:

### 1. Click "Star" on These GitHub Topics
- **AI:** [Artificial Intelligence](https://github.com/topics/artificial-intelligence) · [LLM](https://github.com/topics/llm) · [AI Agents](https://github.com/topics/ai-agents) · [Generative AI](https://github.com/topics/generative-ai)
- **Sites & Web Apps:** [Web App](https://github.com/topics/web-app) · [Self-Hosted](https://github.com/topics/self-hosted) · [Developer Tools](https://github.com/topics/developer-tools)
- **Games:** [Game](https://github.com/topics/game) · [Indie Game](https://github.com/topics/indie-game) · [Browser Game](https://github.com/topics/browser-game) · [Game Dev](https://github.com/topics/gamedev)

### 2. High-Signal Starter Repos & Orgs to Star / Follow
- **AI:** [huggingface](https://github.com/huggingface) · [ollama/ollama](https://github.com/ollama/ollama) · [Shubhamsaboo/awesome-llm-apps](https://github.com/Shubhamsaboo/awesome-llm-apps) · [e2b-dev/awesome-ai-agents](https://github.com/e2b-dev/awesome-ai-agents)
- **New Sites & Tools:** [sindresorhus/awesome](https://github.com/sindresorhus/awesome) · [awesome-selfhosted/awesome-selfhosted](https://github.com/awesome-selfhosted/awesome-selfhosted) · [ripienaar/free-for-dev](https://github.com/ripienaar/free-for-dev)
- **Games:** [bobeff/open-source-games](https://github.com/bobeff/open-source-games) · [godotengine/godot](https://github.com/godotengine/godot) · [leereilly/games](https://github.com/leereilly/games)

### 3. Live One-Click Discovery Portals
- [🔥 GitHub Trending Today](https://github.com/trending?since=daily) · [🧭 GitHub Explore](https://github.com/explore) · [✨ GitHub Collections](https://github.com/collections)
"""


def fetch_github_repos_multi(
    queries: list[str],
    limit: int = 6,
    require_homepage: bool = False,
    token: str | None = None,
    fetcher: Fetcher = default_fetcher,
) -> list[dict]:
    """Run multiple GitHub repo search queries, deduplicate, and return top items by stars."""
    combined: dict[str, dict] = {}
    for q in queries:
        for repo in fetch_github_repos(
            q,
            limit=limit,
            require_homepage=require_homepage,
            token=token,
            fetcher=fetcher,
        ):
            existing = combined.get(repo["name"])
            if not existing or repo["stars"] > existing["stars"]:
                combined[repo["name"]] = repo
    return sorted(combined.values(), key=lambda r: r["stars"], reverse=True)[:limit]


def collect_sections(now_utc: dt.datetime, token: str | None = None) -> dict:
    """Fetch all discovery sections with graceful per-source isolation."""
    since_30d = (now_utc - dt.timedelta(days=30)).strftime("%Y-%m-%d")
    since_60d = (now_utc - dt.timedelta(days=60)).strftime("%Y-%m-%d")

    ai_repos = fetch_github_repos_multi(
        [
            f"topic:ai created:>{since_30d}",
            f"topic:llm created:>{since_30d}",
            f"topic:ai-agent created:>{since_30d}",
        ],
        limit=6,
        token=token,
    )
    ai_news = fetch_multi_rss(AI_NEWS_FEEDS, per_feed=3, total_limit=6)

    hn_sites = fetch_hn_show_sites(limit=4)
    ph_raw = fetch_multi_rss(SITE_LAUNCH_FEEDS, per_feed=3, total_limit=3)
    ph_sites = [{"title": i["title"], "url": i["url"], "meta": i["source"]} for i in ph_raw]
    # Interleave Show HN + Product Hunt for variety
    new_sites: list[dict] = []
    seen_site_urls: set[str] = set()
    for idx in range(max(len(hn_sites), len(ph_sites))):
        for bucket in (hn_sites, ph_sites):
            if idx < len(bucket):
                entry = bucket[idx]
                norm = entry["url"].rstrip("/").lower()
                if norm not in seen_site_urls:
                    seen_site_urls.add(norm)
                    new_sites.append(entry)
            if len(new_sites) >= 6:
                break
        if len(new_sites) >= 6:
            break

    site_repos = fetch_github_repos_multi(
        [
            f"topic:web-app created:>{since_60d}",
            f"topic:self-hosted created:>{since_60d}",
            f"topic:webapp created:>{since_60d}",
        ],
        limit=5,
        require_homepage=True,
        token=token,
    )

    steam_games = fetch_steam_new_releases(limit=3)
    ftg_games = fetch_freetogame_new(limit=3)
    new_games: list[dict] = []
    for idx in range(max(len(steam_games), len(ftg_games))):
        for bucket in (steam_games, ftg_games):
            if idx < len(bucket):
                new_games.append(bucket[idx])
    new_games = new_games[:6]

    game_repos = fetch_github_repos_multi(
        [
            f"topic:game created:>{since_60d}",
            f"topic:gamedev created:>{since_60d}",
            f"topic:browser-game created:>{since_60d}",
        ],
        limit=5,
        token=token,
    )
    game_news = fetch_multi_rss(GAME_NEWS_FEEDS, per_feed=3, total_limit=6)

    return {
        "ai_repos": ai_repos,
        "ai_news": ai_news,
        "new_sites": new_sites,
        "site_repos": site_repos,
        "new_games": new_games,
        "game_repos": game_repos,
        "game_news": game_news,
    }


def main(argv: list[str] | None = None) -> int:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    out_path = repo_root / "README.md"
    if argv and len(argv) > 1:
        out_path = pathlib.Path(argv[1])

    now_utc = dt.datetime.now(dt.timezone.utc)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None
    sections = collect_sections(now_utc=now_utc, token=token)
    content = render_readme(sections=sections, updated_utc=now_utc)
    out_path.write_text(content, encoding="utf-8")

    counts = {k: len(v) for k, v in sections.items()}
    print(f"Updated {out_path} with item counts: {json.dumps(counts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
