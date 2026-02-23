"""Веб-поиск для агентов с retry/backoff, fallback-провайдерами и кэшированием."""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class WebSearchResult:
    query: str
    items: list[dict[str, str]]
    error: str | None = None


class WebSearcher:
    def __init__(
        self,
        cache_dir: Path | None = None,
        retries: int = 2,
        timeout_sec: int = 12,
        backoff_sec: float = 0.8,
        verify_tls: bool = True,
        ca_file: str | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.retries = max(0, retries)
        self.timeout_sec = max(1, timeout_sec)
        self.backoff_sec = max(0.1, backoff_sec)
        self.verify_tls = verify_tls
        self.ca_file = ca_file
        self.ssl_context = self._build_ssl_context()
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _build_ssl_context(self) -> ssl.SSLContext:
        if not self.verify_tls:
            return ssl._create_unverified_context()

        candidate = (self.ca_file or os.getenv("WEB_SEARCH_CA_BUNDLE") or os.getenv("SSL_CERT_FILE") or "").strip()
        if candidate and Path(candidate).exists():
            return ssl.create_default_context(cafile=candidate)

        try:
            import certifi  # type: ignore

            return ssl.create_default_context(cafile=certifi.where())
        except Exception:
            return ssl.create_default_context()

    def _cache_file(self, query: str, limit: int) -> Path | None:
        if not self.cache_dir:
            return None
        key = hashlib.sha256(f"{query}|{limit}".encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.json"

    def _from_cache(self, query: str, limit: int) -> WebSearchResult | None:
        file = self._cache_file(query, limit)
        if not file or not file.exists():
            return None
        try:
            payload = json.loads(file.read_text(encoding="utf-8"))
            items = payload.get("items") if isinstance(payload, dict) else None
            if isinstance(items, list):
                return WebSearchResult(query=query, items=[{"title": str(i.get("title", "")), "url": str(i.get("url", ""))} for i in items if isinstance(i, dict)])
        except Exception:
            return None
        return None

    def _save_cache(self, query: str, limit: int, result: WebSearchResult) -> None:
        file = self._cache_file(query, limit)
        if not file:
            return
        file.write_text(
            json.dumps({"query": query, "items": result.items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _search_duckduckgo_html(self, query: str, limit: int) -> list[dict[str, str]]:
        encoded = urllib.parse.quote_plus(query)
        url = f"https://duckduckgo.com/html/?q={encoded}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=self.timeout_sec, context=self.ssl_context) as response:
            html = response.read().decode("utf-8", errors="ignore")

        links = re.findall(
            r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            html,
            flags=re.IGNORECASE | re.DOTALL,
        )
        items: list[dict[str, str]] = []
        for href, title_html in links[:limit]:
            title = re.sub(r"<.*?>", "", title_html).strip()
            items.append({"title": title, "url": href})
        return items

    def _search_duckduckgo_lite(self, query: str, limit: int) -> list[dict[str, str]]:
        encoded = urllib.parse.quote_plus(query)
        url = f"https://lite.duckduckgo.com/lite/?q={encoded}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=self.timeout_sec, context=self.ssl_context) as response:
            html = response.read().decode("utf-8", errors="ignore")

        links = re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, flags=re.IGNORECASE | re.DOTALL)
        items: list[dict[str, str]] = []
        for href, title_html in links:
            title = re.sub(r"<.*?>", "", title_html).strip()
            if not title or "duckduckgo" in href.lower():
                continue
            items.append({"title": title, "url": href})
            if len(items) >= limit:
                break
        return items

    def search(self, query: str, limit: int = 5) -> WebSearchResult:
        cached = self._from_cache(query, limit)
        if cached is not None:
            return cached

        providers = [self._search_duckduckgo_html, self._search_duckduckgo_lite]
        last_error: Exception | None = None

        for provider in providers:
            for attempt in range(self.retries + 1):
                try:
                    items = provider(query, limit)
                    result = WebSearchResult(query=query, items=items)
                    self._save_cache(query, limit, result)
                    return result
                except Exception as exc:
                    last_error = exc
                    if attempt < self.retries:
                        time.sleep(self.backoff_sec * (attempt + 1))

        error_text = f"{last_error.__class__.__name__}: {last_error}" if last_error else "unknown-search-error"
        return WebSearchResult(query=query, items=[], error=error_text)
