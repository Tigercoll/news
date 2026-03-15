from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
from typing import Any, Iterable, Sequence
import urllib.error
import urllib.request


SOURCE_SUFFIXES = ("reuters", "ap", "associated press", "bloomberg", "bbc")
DEFAULT_OUTPUT = "daily_news.md"
DEFAULT_DAYS = 2
DEFAULT_MAX_RESULTS = 8
CATEGORY_CONFIG = (
    ("world", "国际热点新闻", "国际热点新闻"),
    ("china", "国内热点新闻", "国内热点新闻"),
    ("ai", "AI热点新闻", "AI 热点新闻"),
    ("tech", "科技热点新闻", "科技热点新闻"),
)


@dataclass(frozen=True)
class NewsItem:
    title: str
    url: str
    source: str
    published_at: str | None
    snippet: str
    provider: str
    category: str


@dataclass(frozen=True)
class DigestSection:
    category_key: str
    category_title: str
    items: list[NewsItem]


class BaseSummarizer:
    name = "BaseSummarizer"

    def summarize(self, item: NewsItem) -> str:
        raise NotImplementedError


class RuleBasedSummarizer(BaseSummarizer):
    name = "RuleBasedSummarizer"

    def summarize(self, item: NewsItem) -> str:
        snippet = _clean_text(item.snippet)
        if snippet:
            return f"这条新闻聚焦于{item.title}。摘要片段：{snippet}"
        source = item.source.strip() or "新闻源"
        return f"{item.title}。当前仅保留标题与来源信息，来源：{source}。"


class LLMSummarizer(BaseSummarizer):
    name = "LLMSummarizer"

    def summarize(self, item: NewsItem) -> str:
        raise NotImplementedError("LLM summarizer is not configured yet.")


class TavilyClient:
    def __init__(self, api_key: str | None = None, *, max_results: int = DEFAULT_MAX_RESULTS) -> None:
        self.api_key = api_key or os.environ.get("TAVILY_API_KEY", "").strip()
        self.max_results = max_results

    def search(self, query: str, *, days: int = DEFAULT_DAYS) -> list[dict[str, Any]]:
        payload = {
            "query": query,
            "topic": "news",
            "days": max(days, 1),
            "max_results": self.max_results,
            "include_answer": False,
        }
        response = _post_json(
            "https://api.tavily.com/search",
            payload,
            headers={
                "Authorization": f"Bearer {self._require_api_key()}",
                "Content-Type": "application/json",
            },
        )
        return response.get("results", [])

    def _require_api_key(self) -> str:
        if not self.api_key:
            raise ValueError("Missing TAVILY_API_KEY environment variable.")
        return self.api_key


class ExaClient:
    def __init__(self, api_key: str | None = None, *, max_results: int = DEFAULT_MAX_RESULTS) -> None:
        self.api_key = api_key or os.environ.get("EXA_API_KEY", "").strip()
        self.max_results = max_results

    def search(self, query: str, *, days: int = DEFAULT_DAYS) -> list[dict[str, Any]]:
        payload = {
            "query": query,
            "category": "news",
            "numResults": self.max_results,
            "contents": {"text": True},
            "startPublishedDate": _iso_day_start(days),
        }
        response = _post_json(
            "https://api.exa.ai/search",
            payload,
            headers={
                "x-api-key": self._require_api_key(),
                "Content-Type": "application/json",
            },
        )
        return response.get("results", [])

    def _require_api_key(self) -> str:
        if not self.api_key:
            raise ValueError("Missing EXA_API_KEY environment variable.")
        return self.api_key


def _post_json(url: str, payload: dict[str, Any], *, headers: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} calling {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error calling {url}: {exc.reason}") from exc


def _iso_day_start(days: int) -> str:
    cutoff = datetime.utcnow().replace(microsecond=0) - timedelta(days=max(days, 0))
    return cutoff.isoformat() + "Z"


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_title(title: str) -> str:
    lowered = _clean_text(title).lower()
    cleaned = re.sub(r"[|:]+", "-", lowered)
    pattern = r"\s*-\s*(" + "|".join(re.escape(suffix) for suffix in SOURCE_SUFFIXES) + r")$"
    return re.sub(pattern, "", cleaned).strip()


def normalize_tavily_result(raw: dict[str, Any], *, category: str) -> NewsItem:
    return NewsItem(
        title=_clean_text(str(raw.get("title") or "")),
        url=str(raw.get("url") or ""),
        source=_clean_text(str(raw.get("source") or raw.get("site_name") or "Tavily")),
        published_at=str(raw.get("published_date") or raw.get("publishedAt") or "") or None,
        snippet=_clean_text(str(raw.get("content") or raw.get("snippet") or "")),
        provider="tavily",
        category=category,
    )


def normalize_exa_result(raw: dict[str, Any], *, category: str) -> NewsItem:
    return NewsItem(
        title=_clean_text(str(raw.get("title") or "")),
        url=str(raw.get("url") or ""),
        source=_clean_text(str(raw.get("author") or raw.get("source") or raw.get("site") or "Exa")),
        published_at=str(raw.get("publishedDate") or raw.get("published_date") or "") or None,
        snippet=_clean_text(str(raw.get("text") or raw.get("snippet") or "")),
        provider="exa",
        category=category,
    )


def _published_sort_key(value: str | None) -> tuple[int, str]:
    if not value:
        return (0, "")
    return (1, value)


def _item_score(item: NewsItem) -> tuple[int, tuple[int, str], int]:
    provider_bonus = 1 if item.provider == "exa" else 0
    return (len(item.snippet), _published_sort_key(item.published_at), provider_bonus)


def deduplicate_items(items: Iterable[NewsItem]) -> list[NewsItem]:
    best_by_url: dict[str, NewsItem] = {}
    for item in items:
        if not item.url or not item.title:
            continue
        current = best_by_url.get(item.url)
        if current is None or _item_score(item) > _item_score(current):
            best_by_url[item.url] = item

    best_by_title: dict[str, NewsItem] = {}
    for item in best_by_url.values():
        normalized_title = normalize_title(item.title)
        current = best_by_title.get(normalized_title)
        if current is None or _item_score(item) > _item_score(current):
            best_by_title[normalized_title] = item

    return sorted(best_by_title.values(), key=_item_score, reverse=True)


def select_top_items(items: Iterable[NewsItem], limit: int = 5) -> list[NewsItem]:
    return deduplicate_items(items)[:limit]


def build_sections(
    *,
    tavily_client: TavilyClient | Any,
    exa_client: ExaClient | Any,
    days: int,
) -> list[DigestSection]:
    buckets = {category_key: [] for category_key, _, _ in CATEGORY_CONFIG}
    requests: list[tuple[str, str, Any, Any]] = []
    for category_key, _category_title, query in CATEGORY_CONFIG:
        requests.append((category_key, query, tavily_client.search, normalize_tavily_result))
        requests.append((category_key, query, exa_client.search, normalize_exa_result))

    with ThreadPoolExecutor(max_workers=len(requests)) as executor:
        future_map = {
            executor.submit(search_fn, query, days=days): (category_key, normalize_fn)
            for category_key, query, search_fn, normalize_fn in requests
        }
        for future in as_completed(future_map):
            category_key, normalize_fn = future_map[future]
            for raw in future.result():
                buckets[category_key].append(normalize_fn(raw, category=category_key))

    sections: list[DigestSection] = []
    for category_key, category_title, _query in CATEGORY_CONFIG:
        sections.append(
            DigestSection(
                category_key=category_key,
                category_title=category_title,
                items=select_top_items(buckets[category_key], limit=5),
            )
        )
    return sections


def render_markdown(
    sections: Sequence[DigestSection],
    *,
    generated_at: datetime,
    summarizer_name: str,
    summarizer: BaseSummarizer | None = None,
) -> str:
    lines = [
        "# 每日新闻汇总",
        "",
        f"> 生成时间：{generated_at.strftime('%Y-%m-%d %H:%M')}",
        "> 数据源：Tavily + Exa",
        f"> 摘要方式：{summarizer_name}",
        "",
    ]

    active_summarizer = summarizer or RuleBasedSummarizer()
    for section in sections:
        lines.append(f"## {section.category_title}")
        lines.append("")
        if not section.items:
            lines.append("- 暂无足够新闻结果")
            lines.append("")
            continue
        for index, item in enumerate(section.items, start=1):
            lines.append(f"### {index}. {item.title}")
            lines.append(f"- 来源：{item.source or '未知来源'}")
            lines.append(f"- 链接：{item.url}")
            lines.append(f"- 摘要：{active_summarizer.summarize(item)}")
            lines.append("")

    return "\n".join(lines).strip() + "\n"


def generate_digest(
    *,
    tavily_client: TavilyClient | Any | None = None,
    exa_client: ExaClient | Any | None = None,
    output_path: str | Path = DEFAULT_OUTPUT,
    days: int = DEFAULT_DAYS,
    summarizer: BaseSummarizer | None = None,
) -> str:
    active_tavily = tavily_client or TavilyClient()
    active_exa = exa_client or ExaClient()
    active_summarizer = summarizer or RuleBasedSummarizer()
    sections = build_sections(tavily_client=active_tavily, exa_client=active_exa, days=days)
    markdown = render_markdown(
        sections,
        generated_at=datetime.now(),
        summarizer_name=active_summarizer.name,
        summarizer=active_summarizer,
    )
    path = Path(output_path)
    path.write_text(markdown, encoding="utf-8")
    return markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate a daily news Markdown digest.")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="Output Markdown file path.")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Search window in days.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    generate_digest(output_path=args.output, days=args.days)
    print(f"Generated {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
