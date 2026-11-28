"""
Google Maps scraping entry point.

All scraping runs through gosom/google-maps-scraper, a pinned Go binary that
drives Chromium with Playwright (see gosom.py). This module keeps the name the
rest of mapo imports (backend.server, backend.scrapers.jobs).
"""

from . import gosom


async def scrape_places(data, progress_cb=None):
    """
    Scrape one query (or a list of place links) with gosom.

    Args:
        data: dict with query, max, lang, geo_coordinates, zoom, radius_meters,
            and optionally links (Google Maps place URLs to scrape directly)
        progress_cb: optional async callback(found, scraped, elapsed)

    Returns:
        {"query": str, "places": list[dict]}
    """
    return await gosom.scrape_places(data, progress_cb)
