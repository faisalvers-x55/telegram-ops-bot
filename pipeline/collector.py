"""Stage 1: collect data from the web and from the inbox folder.

Author: Faisal Ahmed
"""

import asyncio
import json
import shutil
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}


class CollectionError(Exception):
    """The source website could not be read."""


def parse_page(html, page_url):
    """Turn one catalogue page into a list of book records."""
    soup = BeautifulSoup(html, "html.parser")
    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records = []
    for card in soup.select("article.product_pod"):
        link = card.select_one("h3 a")
        rating_word = card.select_one("p.star-rating")["class"][-1]
        records.append(
            {
                "title": link["title"],
                "price_gbp": card.select_one(".price_color").get_text().strip().lstrip("£"),
                "rating": RATINGS.get(rating_word, 0),
                "availability": card.select_one(".availability").get_text(strip=True),
                "url": urljoin(page_url, link["href"]),
                "scraped_at_utc": scraped_at,
            }
        )
    return records


async def fetch(client, url, attempts=3):
    """Download one page, retrying short network problems."""
    for attempt in range(1, attempts + 1):
        try:
            response = await client.get(url)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as error:
            if attempt == attempts:
                raise CollectionError(f"Could not download {url} ({type(error).__name__})") from error
            await asyncio.sleep(attempt)


def save_page(folder, number, html, records):
    (folder / f"page-{number:03}.html").write_bytes(html)
    (folder / f"page-{number:03}.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def copy_inbox(inbox, folder):
    if not inbox.is_dir():
        return
    for file in sorted(inbox.iterdir()):
        if file.is_file() and not file.name.startswith("."):
            # The prefix stops an inbox file replacing a scraped page.
            shutil.copy2(file, folder / f"inbox-{file.name}")


async def collect(settings, folder, on_progress):
    """Fill the incoming folder. Each await lets the bot answer other commands."""
    total = settings.scrape_pages
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        for number in range(1, total + 1):
            await on_progress(f"Stage 1/3 Scraping: page {number} of {total}")
            url = urljoin(settings.scrape_url, f"catalogue/page-{number}.html")
            html = await fetch(client, url)
            records = await asyncio.to_thread(parse_page, html, url)
            await asyncio.to_thread(save_page, folder, number, html, records)
            if number < total:
                # A short pause keeps the load on the website low.
                await asyncio.sleep(settings.scrape_delay)
    await asyncio.to_thread(copy_inbox, settings.inbox_dir, folder)
