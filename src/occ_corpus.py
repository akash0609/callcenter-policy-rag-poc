"""Download and prepare a local OCC Comptroller's Handbook corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

INDEX_URL = "https://www.occ.gov/publications-and-resources/publications/comptrollers-handbook/index-comptrollers-handbook.html"
USER_AGENT = "banking-agentic-ai-rag-poc/1.0"


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append((href, ""))

    def handle_data(self, data: str) -> None:
        if self.links:
            href, title = self.links[-1]
            self.links[-1] = (href, f"{title} {data}".strip())


def fetch(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=45) as response:
        return response.read()


def discover_pdf_urls(index_url: str = INDEX_URL) -> list[dict[str, str]]:
    parser = LinkParser()
    parser.feed(fetch(index_url).decode("utf-8", "ignore"))
    landing_pages = {
        urljoin(index_url, href).split("#", 1)[0]
        for href, _ in parser.links
        if "comptrollers-handbook/files/" in urljoin(index_url, href)
        and not href.lower().split("?", 1)[0].endswith(".pdf")
    }
    candidates: dict[str, dict[str, str]] = {}

    def add_pdf(pdf_url: str, title: str) -> None:
        clean_url = pdf_url.split("#", 1)[0]
        if urlparse(clean_url).netloc != "www.occ.gov" or not clean_url.lower().split("?", 1)[0].endswith(".pdf"):
            return
        candidates.setdefault(clean_url, {"url": clean_url, "title": title.strip()})

    for href, title in parser.links:
        add_pdf(urljoin(index_url, href), title)
    for page_url in sorted(landing_pages):
        try:
            page_parser = LinkParser()
            page_parser.feed(fetch(page_url).decode("utf-8", "ignore"))
            for href, title in page_parser.links:
                add_pdf(urljoin(page_url, href), title or page_url)
            time.sleep(0.05)
        except Exception as exc:
            print(f"warning: could not inspect {page_url}: {exc}")
    return sorted(candidates.values(), key=lambda item: (item["title"], item["url"]))


def safe_name(title: str, url: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("._")
    return f"{(stem or Path(urlparse(url).path).stem or 'occ_document')[:120]}.pdf"


def download_corpus(output_dir: Path, limit: int = 15) -> dict[str, int]:
    output_dir.mkdir(parents=True, exist_ok=True)
    urls = discover_pdf_urls()
    records: list[dict[str, str]] = []
    print(f"discovered {len(urls)} OCC PDFs; downloading up to {limit}")
    for position, item in enumerate(urls[:limit], start=1):
        path = output_dir / safe_name(item["title"], item["url"])
        try:
            content = fetch(item["url"])
            path.write_bytes(content)
            records.append({**item, "filename": path.name, "sha256": hashlib.sha256(content).hexdigest(), "bytes": str(len(content))})
            print(f"[{position}/{min(limit, len(urls))}] {path.name}")
        except Exception as exc:
            print(f"warning: could not download {item['url']}: {exc}")
    (output_dir / "manifest.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    return {"discovered": len(urls), "downloaded": len(records), "requested": limit}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/occ_handbook"))
    parser.add_argument("--limit", type=int, default=15)
    args = parser.parse_args()
    print(download_corpus(args.output, max(1, args.limit)))