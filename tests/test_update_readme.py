import datetime as dt
import json
import unittest

from scripts import update_readme as ur


class TestSanitizeMd(unittest.TestCase):
    def test_strips_html_escapes_md_and_truncates(self):
        raw = "  <b>Hello</b> &amp; [world] | line1\nline2  "
        self.assertEqual(ur.sanitize_md(raw, max_len=100), "Hello & (world) / line1 line2")

    def test_truncates_with_ellipsis(self):
        text = "A" * 50
        out = ur.sanitize_md(text, max_len=20)
        self.assertEqual(len(out), 20)
        self.assertTrue(out.endswith("..."))

    def test_handles_none_and_empty(self):
        self.assertEqual(ur.sanitize_md(None), "")
        self.assertEqual(ur.sanitize_md("   "), "")


class TestFeedParsing(unittest.TestCase):
    def test_parses_rss2_items(self):
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>New Open Model Released</title>
            <link>https://example.com/model</link>
            <pubDate>Sun, 27 Dec 2026 10:00:00 GMT</pubDate>
          </item>
          <item>
            <title></title>
            <link>https://example.com/empty</link>
          </item>
        </channel></rss>"""
        items = ur.parse_rss_or_atom(xml, source="TechNews", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "New Open Model Released")
        self.assertEqual(items[0]["url"], "https://example.com/model")
        self.assertEqual(items[0]["source"], "TechNews")

    def test_parses_atom_with_namespace(self):
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>Cool Product Launch</title>
            <link rel="alternate" href="https://example.com/launch"/>
            <updated>2026-12-27T12:00:00Z</updated>
          </entry>
        </feed>"""
        items = ur.parse_rss_or_atom(xml, source="ProductHunt", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Cool Product Launch")
        self.assertEqual(items[0]["url"], "https://example.com/launch")
        self.assertEqual(items[0]["source"], "ProductHunt")

    def test_malformed_xml_returns_empty_list(self):
        self.assertEqual(ur.parse_rss_or_atom(b"<broken><xml", source="BadFeed"), [])

    def test_fetch_multi_rss_isolates_failures_deduplicates_and_interleaves(self):
        rss_a = b"""<rss><channel>
          <item><title>AI One</title><link>https://a.com/1</link></item>
          <item><title>AI Two</title><link>https://a.com/2</link></item>
        </channel></rss>"""
        rss_b = b"""<rss><channel>
          <item><title>AI One</title><link>https://a.com/1</link></item>
          <item><title>AI Three</title><link>https://b.com/3</link></item>
        </channel></rss>"""

        def fake_fetcher(url, headers=None):
            if "fail" in url:
                raise RuntimeError("timeout")
            if "feed-a" in url:
                return rss_a
            return rss_b

        items = ur.fetch_multi_rss(
            [
                ("Broken", "https://fail.example/rss"),
                ("FeedA", "https://feed-a.example/rss"),
                ("FeedB", "https://feed-b.example/rss"),
            ],
            per_feed=3,
            total_limit=5,
            fetcher=fake_fetcher,
        )
        urls = [i["url"] for i in items]
        self.assertEqual(urls, ["https://a.com/1", "https://b.com/3", "https://a.com/2"])


class TestApiFetchers(unittest.TestCase):
    def test_fetch_github_repos_filters_homepage_and_formats(self):
        payload = json.dumps(
            {
                "items": [
                    {
                        "full_name": "org/no-site",
                        "html_url": "https://github.com/org/no-site",
                        "homepage": "",
                        "description": "No live site",
                        "stargazers_count": 500,
                        "language": "TypeScript",
                    },
                    {
                        "full_name": "org/cool-site",
                        "html_url": "https://github.com/org/cool-site",
                        "homepage": "https://cool.example.com",
                        "description": "A cool live web app | fast",
                        "stargazers_count": 320,
                        "language": "TypeScript",
                    },
                ]
            }
        ).encode("utf-8")

        repos = ur.fetch_github_repos(
            "topic:web-app",
            limit=5,
            require_homepage=True,
            fetcher=lambda url, headers=None: payload,
        )
        self.assertEqual(len(repos), 1)
        self.assertEqual(repos[0]["name"], "org/cool-site")
        self.assertEqual(repos[0]["homepage"], "https://cool.example.com")
        self.assertEqual(repos[0]["stars"], 320)

    def test_fetch_github_repos_handles_network_error(self):
        def boom(url, headers=None):
            raise OSError("network down")

        self.assertEqual(ur.fetch_github_repos("topic:ai", fetcher=boom), [])

    def test_fetch_github_repos_multi_dedupes_and_sorts_by_stars(self):
        def fake_fetcher(url, headers=None):
            if "topic%3Aai" in url:
                items = [
                    {"full_name": "a/one", "html_url": "https://github.com/a/one", "stargazers_count": 200, "description": "A"},
                    {"full_name": "b/two", "html_url": "https://github.com/b/two", "stargazers_count": 500, "description": "B"},
                ]
            else:
                items = [
                    {"full_name": "b/two", "html_url": "https://github.com/b/two", "stargazers_count": 500, "description": "B"},
                    {"full_name": "c/three", "html_url": "https://github.com/c/three", "stargazers_count": 900, "description": "C"},
                ]
            return json.dumps({"items": items}).encode("utf-8")

        repos = ur.fetch_github_repos_multi(["topic:ai", "topic:llm"], limit=2, fetcher=fake_fetcher)
        self.assertEqual([r["name"] for r in repos], ["c/three", "b/two"])

    def test_fetch_hn_show_sites_strips_prefix_prioritizes_web_and_skips_missing_urls(self):
        payload = json.dumps(
            {
                "hits": [
                    {"title": "Show HN: Repo Only", "url": "https://github.com/u/repo", "points": 120, "objectID": "0"},
                    {"title": "Show HN: My Cool App", "url": "https://mycool.app", "points": 95, "objectID": "1"},
                    {"title": "Show HN: Ask Only", "url": None, "points": 50, "objectID": "2"},
                ]
            }
        ).encode("utf-8")

        sites = ur.fetch_hn_show_sites(limit=2, fetcher=lambda url, headers=None: payload)
        self.assertEqual([s["url"] for s in sites], ["https://mycool.app", "https://github.com/u/repo"])
        self.assertEqual(sites[0]["title"], "My Cool App")
        self.assertEqual(sites[0]["points"], 95)

    def test_fetch_steam_and_freetogame(self):
        steam_payload = json.dumps(
            {
                "new_releases": {
                    "items": [
                        {"id": 100, "name": "Free Adventure", "final_price": 0, "discounted": False},
                        {
                            "id": 200,
                            "name": "Space Tactics",
                            "final_price": 1499,
                            "currency": "USD",
                            "discounted": True,
                            "discount_percent": 25,
                        },
                    ]
                }
            }
        ).encode("utf-8")
        steam_games = ur.fetch_steam_new_releases(limit=4, fetcher=lambda url, headers=None: steam_payload)
        self.assertEqual(len(steam_games), 2)
        self.assertEqual(steam_games[0]["url"], "https://store.steampowered.com/app/100/")
        self.assertEqual(steam_games[0]["meta"], "Free • Steam")
        self.assertIn("$14.99", steam_games[1]["meta"])
        self.assertIn("-25%", steam_games[1]["meta"])

        ftg_payload = json.dumps(
            [
                {
                    "title": "Silver Palace",
                    "freetogame_profile_url": "https://www.freetogame.com/silver-palace",
                    "genre": "RPG",
                    "platform": "PC (Windows)",
                    "short_description": "Open-world detective RPG.",
                }
            ]
        ).encode("utf-8")
        ftg_games = ur.fetch_freetogame_new(limit=4, fetcher=lambda url, headers=None: ftg_payload)
        self.assertEqual(len(ftg_games), 1)
        self.assertEqual(ftg_games[0]["title"], "Silver Palace")
        self.assertIn("RPG", ftg_games[0]["meta"])


class TestRenderReadme(unittest.TestCase):
    def test_renders_all_sections_and_starter_pack(self):
        now = dt.datetime(2026, 12, 28, 2, 30, tzinfo=dt.timezone.utc)
        sections = {
            "ai_repos": [
                {
                    "name": "demo/ai-agent",
                    "url": "https://github.com/demo/ai-agent",
                    "stars": 1200,
                    "language": "Python",
                    "description": "Fast open AI agent",
                }
            ],
            "ai_news": [{"title": "Big AI Release", "url": "https://news.example/ai", "source": "TechCrunch AI"}],
            "new_sites": [
                {"title": "Cool Web Tool", "url": "https://cool.app", "meta": "Show HN • 88 pts"},
            ],
            "site_repos": [
                {
                    "name": "demo/webtool",
                    "url": "https://github.com/demo/webtool",
                    "homepage": "https://webtool.dev",
                    "stars": 450,
                    "language": "TypeScript",
                    "description": "Open web app",
                }
            ],
            "new_games": [{"title": "Star Drift", "url": "https://store.steampowered.com/app/1/", "meta": "Free • Steam"}],
            "game_repos": [
                {
                    "name": "demo/voxel-game",
                    "url": "https://github.com/demo/voxel-game",
                    "stars": 800,
                    "language": "Rust",
                    "description": "Browser voxel game",
                }
            ],
            "game_news": [{"title": "Next Gen RPG Announced", "url": "https://pcgamer.example/rpg", "source": "PC Gamer"}],
        }
        md = ur.render_readme(sections, updated_utc=now)
        self.assertIn("2026-12-28", md)
        self.assertIn("demo/ai-agent", md)
        self.assertIn("Big AI Release", md)
        self.assertIn("Cool Web Tool", md)
        self.assertIn("https://webtool.dev", md)
        self.assertIn("Star Drift", md)
        self.assertIn("demo/voxel-game", md)
        self.assertIn("Next Gen RPG Announced", md)
        # Starter pack links must always exist
        self.assertIn("https://github.com/topics/artificial-intelligence", md)
        self.assertIn("https://github.com/topics/game", md)

    def test_empty_sections_render_graceful_fallbacks(self):
        now = dt.datetime(2026, 12, 28, 2, 30, tzinfo=dt.timezone.utc)
        empty = {
            "ai_repos": [],
            "ai_news": [],
            "new_sites": [],
            "site_repos": [],
            "new_games": [],
            "game_repos": [],
            "game_news": [],
        }
        md = ur.render_readme(empty, updated_utc=now)
        self.assertIn("temporarily unavailable", md.lower())
        self.assertIn("https://github.com/explore", md)


if __name__ == "__main__":
    unittest.main()
