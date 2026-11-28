"""
Mapo's Google Maps scraper: runs gosom/google-maps-scraper as a subprocess.

gosom (https://github.com/gosom/google-maps-scraper, MIT) is a Go binary that
drives Chromium with Playwright: it scrolls Google Maps search results and opens
each listing (or, in fast mode, fetches results over HTTP). It also takes
Google Maps place links as input, for mapo's direct-links tasks. Mapo tracks it as a
pinned upstream: GOSOM_VERSION in the Dockerfile is the one version in use
(scripts/install_gosom.sh installs it locally, scripts/check_gosom.sh reports a
newer release). This module turns a mapo query into gosom CLI flags, reads its
JSON Lines output as it is written (for progress), and converts every record
into mapo's place dict (the same keys backend/scrapers/extract.py produces).

gosom sends usage telemetry to PostHog unless DISABLE_TELEMETRY=1, so every run
sets it. Proxies are passed in a temporary file, never on the command line
(where other users of the machine could read them in the process list).
"""

import asyncio
import json
import math
import os
import re
import shutil
import tempfile
import urllib.parse
from pathlib import Path
from time import time

import httpx

from backend.config import config
from backend.proxy import proxy_manager

BINARY_NAME = "google-maps-scraper"
# Repo-local install from scripts/install_gosom.sh.
LOCAL_BINARY = Path(__file__).resolve().parents[2] / "bin" / BINARY_NAME

# gosom loads roughly this many listings per scroll of the results panel.
RESULTS_PER_SCROLL = 8
MAX_DEPTH = 30
POLL_SECONDS = 2.0
# gosom exits on its own after this long without new results.
INACTIVITY = "2m"


class GosomError(RuntimeError):
    """The gosom binary is missing, failed, or produced unreadable output."""


class GoogleBlockedError(GosomError):
    """Google answered with its block page (captcha / "unusual traffic")."""

    def __init__(self, query: str, url: str, proxy: str | None, evidence: str):
        self.query = query
        self.url = url
        self.proxy = proxy
        self.evidence = evidence
        where = f"proxy {proxy}" if proxy else "this server's IP (no proxy)"
        super().__init__(f"Google is blocking searches from {where} (captcha page): {evidence}")


# ---------------------------------------------------------------------------
# Block detection
#
# gosom has no captcha handling: when Google blocks it, a search just comes back
# empty. So for an empty search mapo looks for block signs in gosom's log, then
# asks Google the same search once over HTTP through the same proxy.
# ---------------------------------------------------------------------------

BLOCK_LOG = re.compile(r"/sorry/|unusual traffic|captcha|too many requests|\b429\b", re.IGNORECASE)


def mask_proxy(url: str | None) -> str | None:
    """Proxy URL without its password, for messages."""
    if not url:
        return None
    parts = urllib.parse.urlsplit(url)
    if parts.password:
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        return urllib.parse.urlunsplit(parts._replace(netloc=f"{parts.username}:***@{host}"))
    return url


def search_url(query: str, lang: str | None = None) -> str:
    return f"https://www.google.com/maps/search/{urllib.parse.quote(query)}?hl={lang or 'en'}"


def block_in_log(log: str) -> str | None:
    """The first gosom log line that shows a Google block, if any."""
    for line in log.splitlines():
        if BLOCK_LOG.search(line):
            return line.strip()[:300]
    return None


async def probe_block(url: str, proxy_url: str | None = None) -> str | None:
    """Ask Google once over HTTP; a description of the block, or None if not blocked."""
    try:
        async with httpx.AsyncClient(proxy=proxy_url, timeout=15, follow_redirects=False,
                                     headers={"User-Agent": "Mozilla/5.0"}) as client:
            resp = await client.get(url)
    except httpx.HTTPError:
        return None  # can't tell; don't report a block we didn't see
    location = resp.headers.get("location", "")
    if resp.status_code == 429:
        return "HTTP 429 from Google"
    if "/sorry/" in location:
        return "redirected to Google's /sorry/ captcha page"
    if "unusual traffic" in resp.text.lower():
        return "Google's 'unusual traffic' page"
    return None


def find_binary() -> str:
    """Path of the gosom binary: $MAPO_GOSOM_BIN, then ./bin/, then PATH."""
    env = os.environ.get("MAPO_GOSOM_BIN")
    if env:
        return env
    if LOCAL_BINARY.exists():
        return str(LOCAL_BINARY)
    found = shutil.which(BINARY_NAME)
    if found:
        return found
    raise GosomError(
        f"{BINARY_NAME} not found. Run scripts/install_gosom.sh or set MAPO_GOSOM_BIN."
    )


def depth_for(max_results: int) -> int:
    """Scroll depth for gosom's -depth flag, enough for max_results listings."""
    return max(1, min(MAX_DEPTH, math.ceil(max_results / RESULTS_PER_SCROLL)))


def use_fast_mode(data: dict) -> bool:
    """Fast mode (no browser) when enabled and possible: it searches around
    coordinates, so searches without them, and place links, use browser mode."""
    return bool(config.scraping.gosom_fast_mode and data.get("geo_coordinates") and not data.get("links"))


def build_command(data: dict, binary: str, queries_file: str, results_file: str,
                  proxies_file: str | None = None) -> list[str]:
    """gosom CLI arguments for one mapo query (data as passed to scrape_places)."""
    sc = config.scraping
    cmd = [
        binary,
        "-input", queries_file,
        "-results", results_file,
        "-json",
        "-depth", str(depth_for(int(data["max"]))),
        "-c", str(max(1, sc.concurrency)),
        "-lang", data.get("lang") or "en",
        "-exit-on-inactivity", INACTIVITY,
    ]
    geo = data.get("geo_coordinates")
    if geo:
        cmd += ["-geo", str(geo).replace(" ", "")]
        zoom = data.get("zoom") or sc.default_zoom
        cmd += ["-zoom", str(int(round(float(zoom))))]
    if use_fast_mode(data):
        cmd.append("-fast-mode")
        if data.get("radius_meters"):
            cmd += ["-radius", str(float(data["radius_meters"]))]
    if sc.gosom_emails:
        cmd.append("-email")
    if not sc.headless:
        cmd.append("-debug")
    if proxies_file:
        cmd += ["-proxies-file", proxies_file]
    return cmd


def run_env() -> dict:
    """Environment for the gosom process: telemetry always off."""
    env = dict(os.environ)
    env["DISABLE_TELEMETRY"] = "1"
    return env


# ---------------------------------------------------------------------------
# gosom record -> mapo place
# ---------------------------------------------------------------------------

def _status(raw: str) -> tuple[str, bool, bool]:
    text = (raw or "").lower()
    if "permanently closed" in text:
        return "permanently_closed", False, True
    if "temporarily closed" in text:
        return "temporarily_closed", True, False
    return "operational", False, False


def _about(sections) -> dict:
    about = {}
    for section in sections or []:
        name = section.get("name")
        options = [o.get("name") for o in section.get("options") or [] if o.get("enabled") and o.get("name")]
        if name and options:
            about[name] = options
    return about


def _reviews(raw) -> list[dict]:
    reviews = []
    for r in raw or []:
        reviews.append({
            "name": r.get("Name"),
            "rating": r.get("Rating"),
            "review_text": r.get("Description") or None,
            "published_at": r.get("When") or None,
            "review_photos": r.get("Images") or [],
        })
    return reviews


def to_place(entry: dict, query: str) -> dict:
    """Convert one gosom JSON record into a mapo place dict."""
    lat = entry.get("latitude")
    lng = entry.get("longitude", entry.get("longtitude"))
    status, temp_closed, perm_closed = _status(entry.get("status"))
    hours = entry.get("open_hours") or {}
    addr = entry.get("complete_address") or {}
    owner = entry.get("owner") or {}
    menu = (entry.get("menu") or {}).get("link") or None
    reservations = [r.get("link") for r in entry.get("reservations") or [] if r.get("link")]
    images = [i.get("image") for i in entry.get("images") or [] if i.get("image")]
    reviews_per_rating = {str(k): v for k, v in (entry.get("reviews_per_rating") or {}).items()}
    return {
        "place_id": entry.get("place_id") or None,
        "name": entry.get("title") or None,
        "description": entry.get("description") or None,
        "reviews": entry.get("review_count") or 0,
        "rating": entry.get("review_rating") or 0,
        "website": entry.get("web_site") or None,
        "phone": entry.get("phone") or None,
        "phone_international": None,
        "main_category": entry.get("category") or None,
        "categories": entry.get("categories") or [],
        "address": entry.get("address") or None,
        "detailed_address": {
            "ward": addr.get("borough") or None,
            "street": addr.get("street") or None,
            "city": addr.get("city") or None,
            "postal_code": addr.get("postal_code") or None,
            "state": addr.get("state") or None,
            "country_code": addr.get("country") or None,
        },
        "coordinates": f"{lat},{lng}" if lat and lng else None,
        "plus_code": entry.get("plus_code") or None,
        "time_zone": entry.get("timezone") or None,
        "data_id": entry.get("data_id") or None,
        "link": entry.get("link") or None,
        "reviews_link": entry.get("reviews_link") or None,
        "owner_name": owner.get("name") or None,
        "owner_profile_link": owner.get("link") or None,
        "can_claim": None,
        "status": status,
        "is_temporarily_closed": temp_closed,
        "is_permanently_closed": perm_closed,
        "price_range": entry.get("price_range") or None,
        "workday_timing": hours,
        "closed_on": [day for day, times in hours.items() if times and all(t.lower() == "closed" for t in times)],
        "about": _about(entry.get("about")),
        "menu": menu,
        "reservations": reservations[0] if reservations else None,
        "order_online_links": [o.get("link") for o in entry.get("order_online") or [] if o.get("link")],
        "reviews_per_rating": reviews_per_rating,
        "featured_image": entry.get("thumbnail") or None,
        "images": images,
        "image_count": len(images),
        "popular_times": entry.get("popular_times") or {},
        "featured_reviews": _reviews(entry.get("user_reviews")),
        "emails": entry.get("emails") or [],
        "is_spending_on_ads": False,
        "extraction_quality": "gosom",
        "query": query,
    }


def read_results(path: str) -> list[dict]:
    """Records from a gosom JSON Lines file (a partial last line is ignored).

    Default mode writes one business per line; fast mode writes one line per
    batch, holding a list of businesses.
    """
    records = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue  # line still being written
                if isinstance(item, list):
                    records.extend(r for r in item if isinstance(r, dict))
                elif isinstance(item, dict):
                    records.append(item)
    except FileNotFoundError:
        pass
    return records


async def scrape_places(data: dict, progress_cb=None) -> dict:
    """Run gosom for one query, or for a list of place links (data["links"])."""
    query = data["query"]
    links = [link.strip() for link in data.get("links") or [] if link and link.strip()]
    max_results = len(links) if links else int(data["max"])
    start = time()
    binary = find_binary()

    with tempfile.TemporaryDirectory(prefix="mapo-gosom-") as tmp:
        queries_file = os.path.join(tmp, "queries.txt")
        results_file = os.path.join(tmp, "results.jsonl")
        with open(queries_file, "w", encoding="utf-8") as f:
            lines = links or [query.replace("\n", " ").strip()]
            f.write("\n".join(lines) + "\n")
        proxies_file = None
        if proxy_manager.enabled:
            proxies_file = os.path.join(tmp, "proxies.txt")
            with open(proxies_file, "w", encoding="utf-8") as f:
                f.write("\n".join(config.proxy.urls) + "\n")
            os.chmod(proxies_file, 0o600)

        cmd = build_command(data, binary, queries_file, results_file, proxies_file)
        proc = await asyncio.create_subprocess_exec(
            *cmd, env=run_env(), cwd=tmp,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        stderr_task = asyncio.create_task(proc.stderr.read())
        deadline = start + config.limits.max_runtime_minutes * 60
        seen = 0
        try:
            while proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=POLL_SECONDS)
                except TimeoutError:
                    pass
                count = len(read_results(results_file))
                if progress_cb and count != seen:
                    await progress_cb(max_results, min(count, max_results), time() - start)
                seen = count
                # Enough results, or out of time: stop gosom (it flushes on SIGTERM).
                if proc.returncode is None and (count >= max_results or time() > deadline):
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=15)
                    except TimeoutError:
                        proc.kill()
                        await proc.wait()
        except asyncio.CancelledError:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise
        stderr = (await stderr_task).decode(errors="replace")
        records = read_results(results_file)

    if not records and not links:
        # Empty search: Google may be blocking us. Check the log, then ask Google.
        proxy = config.proxy.urls[0] if proxy_manager.enabled and config.proxy.urls else None
        url = search_url(query, data.get("lang"))
        evidence = block_in_log(stderr) or await probe_block(url, proxy)
        if evidence:
            raise GoogleBlockedError(query, url, mask_proxy(proxy), evidence)

    if proc.returncode not in (0, -15) and not records:
        tail = "\n".join(stderr.strip().splitlines()[-5:])
        raise GosomError(f"gosom exited with code {proc.returncode}: {tail}")

    places, seen_ids = [], set()
    for entry in records:
        place = to_place(entry, query)
        key = place["place_id"] or place["link"]
        if key in seen_ids:
            continue
        seen_ids.add(key)
        places.append(place)
        if len(places) >= max_results:
            break
    if progress_cb:
        await progress_cb(max_results, len(places), time() - start)
    return {"query": query, "places": places}
