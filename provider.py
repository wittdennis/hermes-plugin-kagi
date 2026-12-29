from __future__ import annotations

import html
import re
from typing import Any

import httpx
from hermes_sdk.providers import WebSearchProvider

DEFAULT_BASE_URL = "https://kagi.com/api/v1"


class KagiError(Exception):
    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


class KagiWebSearchProvider(WebSearchProvider):
    name = "kagi"
    display_name = "Kagi"

    def __init__(self, services: Any) -> None:
        self._services = services

    def is_available(self) -> bool:
        return bool(self._api_key())

    def supports_extract(self) -> bool:
        return True

    def get_setup_schema(self) -> dict[str, Any]:
        return {
            "name": self.display_name,
            "badge": "paid",
            "tag": "Search and extract, billed per request.",
            "env_vars": [{"key": "KAGI_API_KEY", "prompt": "Kagi API key", "url": "https://kagi.com/api/keys"}],
        }

    def search(self, query: str, limit: int = 5) -> dict[str, Any]:
        try:
            data = self._post("search", {"query": query, "limit": limit}, timeout=20)
        except KagiError as exc:
            return {"success": False, "error": str(exc)}
        results = ((data.get("data") or {}).get("search") or [])[:limit]
        return {
            "success": True,
            "data": {
                "web": [
                    {
                        "title": _plain_text(r.get("title")),
                        "url": r.get("url") or "",
                        "description": _plain_text(r.get("snippet")),
                        "position": position,
                    }
                    for position, r in enumerate(results, 1)
                ]
            },
        }

    def extract(self, urls: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        try:
            return self._extract(urls)
        except KagiError as exc:
            failure = exc
        # Kagi refuses the whole request when one URL is invalid.
        invalid = _invalid_pages(urls, failure.details)
        valid = [url for url in urls if url not in invalid]
        if not invalid or not valid:
            return [_page(url, url, error=invalid.get(url) or str(failure)) for url in urls]
        try:
            pages = iter(self._extract(valid))
        except KagiError as exc:
            pages = iter([_page(url, url, error=str(exc)) for url in valid])
        return [_page(url, url, error=invalid[url]) if url in invalid else next(pages) for url in urls]

    def _extract(self, urls: list[str]) -> list[dict[str, Any]]:
        data = self._post("extract", {"pages": [{"url": url} for url in urls]}, timeout=60)
        details = _error_details(data)
        invalid = _invalid_pages(urls, details)
        reason = _reason(details) or "Kagi returned no page for this URL"
        pages = {p["url"]: p for p in data.get("data") or []}
        missing = [url for url in urls if url not in pages]
        moved = [page for url, page in pages.items() if url not in urls]
        certain = len(missing) == len(moved) == 1
        results = []
        for url in urls:
            page = pages.get(url) or (moved.pop(0) if moved else {"url": url, "error": invalid.get(url) or reason})
            # Hermes checks the website policy against the URL the content came from.
            source = url if url in pages or certain else page["url"]
            content = page.get("markdown") or ""
            error = "" if content else page.get("error") or "Kagi returned no content"
            results.append(_page(page["url"], source, content, error))
        return results

    def _api_key(self) -> str:
        return (self._services.secrets.get("KAGI_API_KEY") or "").strip()

    def _post(self, endpoint: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        key = self._api_key()
        if not key:
            raise KagiError("KAGI_API_KEY is not set")
        base_url = self._services.settings.get("base_url") or DEFAULT_BASE_URL
        try:
            response = httpx.post(
                f"{base_url.rstrip('/')}/{endpoint}",
                json=body,
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
        except httpx.HTTPError as exc:
            raise KagiError(f"Kagi {endpoint} request failed: {exc}") from exc
        try:
            data = response.json()
        except ValueError:
            data = None
        if not response.is_success:
            details = _error_details(data)
            reason = _reason(details)
            raise KagiError(f"Kagi {endpoint} returned HTTP {response.status_code}{reason and f': {reason}'}", details)
        if not isinstance(data, dict):
            raise KagiError(f"Kagi {endpoint} returned an unexpected response")
        return data


def _plain_text(markup: str | None) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", markup or "")).split())


def _error_details(data: Any) -> list[dict[str, Any]]:
    # The API sends "errors", its OpenAPI spec says "error".
    details = (data.get("errors") or data.get("error")) if isinstance(data, dict) else None
    return [d for d in details if isinstance(d, dict)] if isinstance(details, list) else []


def _error_text(detail: dict[str, Any]) -> str:
    return detail.get("message") or detail.get("code") or ""


def _reason(details: list[dict[str, Any]]) -> str:
    return "; ".join(filter(None, map(_error_text, details)))


def _invalid_pages(urls: list[str], details: list[dict[str, Any]]) -> dict[str, str]:
    invalid = {}
    for detail in details:
        location = re.match(r"pages\[(\d+)\]", detail.get("location") or "")
        if location and int(location[1]) < len(urls):
            invalid[urls[int(location[1])]] = _error_text(detail) or "Kagi rejected this URL"
    return invalid


def _page(url: str, source: str, content: str = "", error: str = "") -> dict[str, Any]:
    page = {"url": url, "title": "", "content": content, "raw_content": content, "metadata": {"sourceURL": source}}
    return {**page, "error": error} if error else page
