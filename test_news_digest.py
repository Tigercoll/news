import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from news import news_digest


def build_item(
    *,
    title: str,
    url: str,
    source: str = "Example",
    published_at: str | None = "2026-03-16T08:00:00Z",
    snippet: str = "Example snippet",
    provider: str = "tavily",
    category: str = "ai",
) -> news_digest.NewsItem:
    return news_digest.NewsItem(
        title=title,
        url=url,
        source=source,
        published_at=published_at,
        snippet=snippet,
        provider=provider,
        category=category,
    )


class DeduplicationTests(unittest.TestCase):
    def test_deduplicate_items_prefers_richer_candidate(self) -> None:
        items = [
            build_item(
                title="OpenAI launches new model - Reuters",
                url="https://a.test/1",
                snippet="short",
                provider="tavily",
            ),
            build_item(
                title="OpenAI launches new model",
                url="https://b.test/2",
                snippet="longer snippet with more detail",
                provider="exa",
                published_at="2026-03-16T08:05:00Z",
            ),
        ]

        deduped = news_digest.deduplicate_items(items)

        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0].url, "https://b.test/2")


class SelectionTests(unittest.TestCase):
    def test_select_top_items_keeps_five_items(self) -> None:
        items = [
            build_item(
                title=f"AI headline {idx}",
                url=f"https://example.com/{idx}",
                snippet=f"snippet {idx}" * (idx + 1),
                published_at=f"2026-03-16T08:0{idx}:00Z",
            )
            for idx in range(7)
        ]

        selected = news_digest.select_top_items(items, limit=5)

        self.assertEqual(len(selected), 5)


class SummarizerTests(unittest.TestCase):
    def test_rule_based_summarizer_falls_back_without_snippet(self) -> None:
        summary = news_digest.RuleBasedSummarizer().summarize(
            build_item(
                title="Example headline",
                url="https://example.com/story",
                snippet="",
                source="Reuters",
                category="tech",
            )
        )

        self.assertIn("Example headline", summary)


class RenderingTests(unittest.TestCase):
    def test_render_markdown_writes_expected_sections(self) -> None:
        sections = [
            news_digest.DigestSection(
                category_key="ai",
                category_title="AI热点新闻",
                items=[
                    build_item(
                        title="Example headline",
                        url="https://example.com/story",
                        source="Reuters",
                        snippet="Example snippet",
                    )
                ],
            )
        ]

        markdown = news_digest.render_markdown(
            sections,
            generated_at=datetime(2026, 3, 16, 8, 30),
            summarizer_name="RuleBasedSummarizer",
        )

        self.assertIn("# 每日新闻汇总", markdown)
        self.assertIn("## AI热点新闻", markdown)
        self.assertIn("- 来源：Reuters", markdown)


class SourceNormalizationTests(unittest.TestCase):
    def test_tavily_result_maps_to_news_item(self) -> None:
        raw = {
            "title": "Headline",
            "url": "https://example.com/story",
            "content": "snippet",
            "published_date": "2026-03-16",
            "source": "Reuters",
        }

        item = news_digest.normalize_tavily_result(raw, category="world")

        self.assertEqual(item.provider, "tavily")
        self.assertEqual(item.snippet, "snippet")
        self.assertEqual(item.category, "world")

    def test_exa_result_maps_to_news_item(self) -> None:
        raw = {
            "title": "Headline",
            "url": "https://example.com/story",
            "text": "snippet",
            "publishedDate": "2026-03-16T08:00:00.000Z",
            "author": "Reuters",
        }

        item = news_digest.normalize_exa_result(raw, category="world")

        self.assertEqual(item.provider, "exa")
        self.assertEqual(item.source, "Reuters")
        self.assertEqual(item.category, "world")


class DigestGenerationTests(unittest.TestCase):
    def test_generate_digest_overwrites_output_file(self) -> None:
        class FakeClient:
            def __init__(self, provider: str) -> None:
                self.provider = provider
                self.calls: list[tuple[str, int]] = []

            def search(self, query: str, *, days: int = 2) -> list[dict[str, str]]:
                self.calls.append((query, days))
                return [
                    {
                        "title": f"{query} headline {self.provider}",
                        "url": f"https://{self.provider}.example.com/{query}",
                        "content": f"{self.provider} content",
                        "text": f"{self.provider} content",
                        "published_date": "2026-03-16",
                        "publishedDate": "2026-03-16T08:00:00.000Z",
                        "source": self.provider,
                        "author": self.provider,
                    }
                ]

        tavily_client = FakeClient("tavily")
        exa_client = FakeClient("exa")

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "daily_news.md"

            markdown = news_digest.generate_digest(
                tavily_client=tavily_client,
                exa_client=exa_client,
                output_path=output_path,
                days=2,
            )

            self.assertTrue(output_path.exists())
            self.assertEqual(output_path.read_text(encoding="utf-8"), markdown)
            self.assertIn("# 每日新闻汇总", markdown)
            self.assertIn("## 国际热点新闻", markdown)
            self.assertEqual(len(tavily_client.calls), 4)
            self.assertEqual(len(exa_client.calls), 4)


if __name__ == "__main__":
    unittest.main()
