"""Tests for backend.scrapers.gosom, mapo's scraper, and its entry point in places.py.

A fake gosom binary (a small Python script) stands in for the real one, so the
subprocess handling is tested without the network.
"""
import json
import stat
import sys
import textwrap

import pytest

from backend.config import config
from backend.scrapers import gosom, places

RECORD = {
    "input_id": "q1",
    "link": "https://www.google.com/maps/place/Sample+Bakery/data=!4m7",
    "cid": "123",
    "title": "Sample Bakery",
    "categories": ["Bakery", "Cafe"],
    "category": "Bakery",
    "address": "1 Main St, Springfield, IL 62701",
    "open_hours": {"Monday": ["7 AM-3 PM"], "Sunday": ["Closed"]},
    "popular_times": {"Monday": {"9": 40}},
    "web_site": "https://bakery.example",
    "phone": "(555) 010-0000",
    "plus_code": "ABCD+12 Springfield",
    "review_count": 42,
    "review_rating": 4.6,
    "reviews_per_rating": {"5": 30, "4": 12},
    "latitude": 39.78,
    "longitude": -89.65,
    "longtitude": -89.65,
    "status": "Open ⋅ Closes 3 PM",
    "description": "Bread and pastries",
    "reviews_link": "https://search.google.com/local/reviews?placeid=PID1",
    "thumbnail": "https://img.example/thumb.jpg",
    "timezone": "America/Chicago",
    "price_range": "$",
    "data_id": "0x1:0x2",
    "place_id": "PID1",
    "images": [{"title": "Front", "image": "https://img.example/1.jpg"}],
    "reservations": [{"link": "https://book.example", "source": "book"}],
    "order_online": [{"link": "https://order.example", "source": "order"}],
    "menu": {"link": "https://menu.example", "source": "menu"},
    "owner": {"id": "o1", "name": "Sample Owner", "link": "https://owner.example"},
    "complete_address": {"borough": "", "street": "1 Main St", "city": "Springfield",
                         "postal_code": "62701", "state": "IL", "country": "US"},
    "about": [{"id": "a", "name": "Service options",
               "options": [{"name": "Takeout", "enabled": True}, {"name": "Delivery", "enabled": False}]}],
    "user_reviews": [{"Name": "A. Reviewer", "Rating": 5, "Description": "Great bread",
                      "Images": [], "When": "a week ago"}],
    "emails": ["hello@bakery.example"],
}


@pytest.fixture
def scraping(monkeypatch):
    """Default scraping settings for each test."""
    sc = config.scraping
    for name, value in {"gosom_fast_mode": False, "gosom_emails": False,
                        "headless": True, "concurrency": 5, "default_zoom": 14}.items():
        monkeypatch.setattr(sc, name, value)
    return sc


def test_to_place_maps_gosom_fields():
    p = gosom.to_place(RECORD, "bakeries in springfield")
    assert p["name"] == "Sample Bakery"
    assert p["place_id"] == "PID1"
    assert p["main_category"] == "Bakery" and p["categories"] == ["Bakery", "Cafe"]
    assert p["rating"] == 4.6 and p["reviews"] == 42
    assert p["website"] == "https://bakery.example"
    assert p["coordinates"] == "39.78,-89.65"
    assert p["detailed_address"]["city"] == "Springfield"
    assert p["detailed_address"]["country_code"] == "US"
    assert p["detailed_address"]["ward"] is None
    assert p["status"] == "operational"
    assert p["closed_on"] == ["Sunday"]
    assert p["about"] == {"Service options": ["Takeout"]}
    assert p["menu"] == "https://menu.example"
    assert p["reservations"] == "https://book.example"
    assert p["order_online_links"] == ["https://order.example"]
    assert p["owner_name"] == "Sample Owner"
    assert p["images"] == ["https://img.example/1.jpg"] and p["image_count"] == 1
    assert p["featured_reviews"][0]["review_text"] == "Great bread"
    assert p["emails"] == ["hello@bakery.example"]
    assert p["query"] == "bakeries in springfield"
    assert p["extraction_quality"] == "gosom"


@pytest.mark.parametrize("raw, expected", [
    ("Permanently closed", ("permanently_closed", False, True)),
    ("Temporarily closed", ("temporarily_closed", True, False)),
    ("", ("operational", False, False)),
])
def test_status(raw, expected):
    assert gosom._status(raw) == expected


def test_to_place_handles_missing_fields():
    p = gosom.to_place({"title": "Bare", "longtitude": 2.0, "latitude": 1.0}, "q")
    assert p["name"] == "Bare"
    assert p["coordinates"] == "1.0,2.0"  # legacy longtitude key
    assert p["images"] == [] and p["emails"] == [] and p["about"] == {}
    assert p["menu"] is None and p["reservations"] is None


@pytest.mark.parametrize("max_results, depth", [(1, 1), (8, 1), (9, 2), (100, 13), (10_000, 30)])
def test_depth_for(max_results, depth):
    assert gosom.depth_for(max_results) == depth


def test_build_command(scraping):
    data = {"query": "q", "max": 40, "lang": "de", "geo_coordinates": "52.52, 13.40", "zoom": 13.6}
    cmd = gosom.build_command(data, "/bin/gosom", "/t/q.txt", "/t/r.jsonl", "/t/p.txt")
    assert cmd[0] == "/bin/gosom"
    def value(flag):
        return cmd[cmd.index(flag) + 1]

    pairs = {f: value(f) for f in ("-input", "-results", "-depth", "-c", "-lang", "-geo", "-zoom", "-proxies-file")}
    assert pairs["-input"] == "/t/q.txt" and pairs["-results"] == "/t/r.jsonl"
    assert "-json" in cmd
    assert pairs["-depth"] == "5" and pairs["-c"] == "5" and pairs["-lang"] == "de"
    assert pairs["-geo"] == "52.52,13.40" and pairs["-zoom"] == "14"
    assert pairs["-proxies-file"] == "/t/p.txt"
    assert "-fast-mode" not in cmd and "-email" not in cmd and "-debug" not in cmd


def test_build_command_options(scraping):
    scraping.gosom_fast_mode = True
    scraping.gosom_emails = True
    scraping.headless = False
    data = {"query": "q", "max": 10, "lang": "en", "geo_coordinates": "1,2", "radius_meters": 2000}
    cmd = gosom.build_command(data, "g", "q", "r")
    assert "-fast-mode" in cmd and "-email" in cmd and "-debug" in cmd
    assert cmd[cmd.index("-radius") + 1] == "2000.0"
    assert "-proxies-file" not in cmd


def test_fast_mode_falls_back_to_browser(scraping):
    """Fast mode needs coordinates; without them, and for place links, gosom uses the browser."""
    scraping.gosom_fast_mode = True
    assert "-fast-mode" not in gosom.build_command({"query": "q", "max": 5, "lang": "en"}, "g", "q", "r")
    links = {"query": "Links", "max": 5, "lang": "en", "geo_coordinates": "1,2", "links": ["https://maps.example/p"]}
    assert "-fast-mode" not in gosom.build_command(links, "g", "q", "r")


def test_run_env_disables_telemetry(monkeypatch):
    monkeypatch.setenv("DISABLE_TELEMETRY", "0")
    assert gosom.run_env()["DISABLE_TELEMETRY"] == "1"


def test_find_binary_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MAPO_GOSOM_BIN", "/opt/custom/gosom")
    assert gosom.find_binary() == "/opt/custom/gosom"


def test_find_binary_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("MAPO_GOSOM_BIN", raising=False)
    monkeypatch.setattr(gosom, "LOCAL_BINARY", tmp_path / "nope")
    monkeypatch.setattr(gosom.shutil, "which", lambda name: None)
    with pytest.raises(gosom.GosomError, match="install_gosom"):
        gosom.find_binary()


def test_read_results_skips_partial_lines(tmp_path):
    f = tmp_path / "r.jsonl"
    f.write_text(json.dumps({"title": "A"}) + "\n" + '{"title": "B", "ph')
    assert [r["title"] for r in gosom.read_results(str(f))] == ["A"]
    assert gosom.read_results(str(tmp_path / "missing.jsonl")) == []


def test_read_results_fast_mode_batches(tmp_path):
    """Fast mode writes a list of businesses per line."""
    f = tmp_path / "r.jsonl"
    f.write_text(json.dumps([{"title": "A"}, {"title": "B"}]) + "\n" + json.dumps({"title": "C"}) + "\n")
    assert [r["title"] for r in gosom.read_results(str(f))] == ["A", "B", "C"]


def _fake_gosom(tmp_path, records, exit_code=0, stderr="fake gosom done"):
    """A stand-in gosom binary: writes records to -results, notes its env and args."""
    script = tmp_path / "fake-gosom"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, os, sys
        args = sys.argv[1:]
        out = args[args.index("-results") + 1]
        with open({str(tmp_path / "seen.json")!r}, "w") as f:
            json.dump({{"args": args, "telemetry": os.environ.get("DISABLE_TELEMETRY"),
                        "query": open(args[args.index("-input") + 1]).read()}}, f)
        with open(out, "w") as f:
            for rec in {records!r}:
                f.write(json.dumps(rec) + "\\n")
        sys.stderr.write({stderr!r} + "\\n")
        sys.exit({exit_code})
        """))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script)


async def test_scrape_places_runs_binary(scraping, monkeypatch, tmp_path):
    records = [dict(RECORD, place_id=f"P{i}", title=f"Shop {i}") for i in range(5)]
    records.insert(2, dict(RECORD, place_id="P0", title="Shop 0 again"))  # duplicate
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, records))
    progress = []

    async def cb(found, scraped, elapsed):
        progress.append(scraped)

    result = await gosom.scrape_places(
        {"query": "shops in town", "max": 4, "lang": "en", "geo_coordinates": None, "zoom": None}, cb)

    assert result["query"] == "shops in town"
    assert [p["place_id"] for p in result["places"]] == ["P0", "P1", "P2", "P3"]
    assert progress and progress[-1] == 4
    seen = json.loads((tmp_path / "seen.json").read_text())
    assert seen["telemetry"] == "1"
    assert seen["query"] == "shops in town\n"
    assert "-json" in seen["args"]


async def test_scrape_places_reports_failure(scraping, monkeypatch, tmp_path):
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, [], exit_code=3))
    with pytest.raises(gosom.GosomError, match="code 3"):
        await gosom.scrape_places({"query": "q", "max": 5, "lang": "en"})


async def test_proxies_go_in_a_private_file(scraping, monkeypatch, tmp_path):
    monkeypatch.setattr(gosom.proxy_manager, "_proxies", ["http://u:secret@proxy:8080"])
    monkeypatch.setattr(config.proxy, "urls", ["http://u:secret@proxy:8080"])
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, [RECORD]))
    await gosom.scrape_places({"query": "q", "max": 5, "lang": "en"})
    args = json.loads((tmp_path / "seen.json").read_text())["args"]
    assert "-proxies-file" in args
    assert not any("secret" in a for a in args)  # credentials never on the command line


async def test_places_entry_point_uses_gosom(scraping, monkeypatch):
    called = {}

    async def fake(data, progress_cb=None):
        called["data"] = data
        return {"query": data["query"], "places": []}

    monkeypatch.setattr(gosom, "scrape_places", fake)
    await places.scrape_places({"query": "q", "max": 5, "lang": "en", "geo_coordinates": None, "zoom": 14})
    assert called["data"]["query"] == "q"


async def test_direct_links_go_to_gosom(scraping, monkeypatch, tmp_path):
    """Place links become gosom's input lines; the limit is the number of links."""
    links = ["https://www.google.com/maps/place/A/data=1", " https://www.google.com/maps/place/B/data=2 "]
    records = [dict(RECORD, place_id=f"L{i}") for i in range(3)]
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, records))
    result = await places.scrape_places({"query": "Links", "max": 100, "lang": "en",
                                         "geo_coordinates": None, "zoom": 14, "links": links})
    seen = json.loads((tmp_path / "seen.json").read_text())
    assert seen["query"] == "https://www.google.com/maps/place/A/data=1\nhttps://www.google.com/maps/place/B/data=2\n"
    assert [p["place_id"] for p in result["places"]] == ["L0", "L1"]


# ---------------------------------------------------------------------------
# Google block (captcha) detection
# ---------------------------------------------------------------------------

SORRY_LOG = '{"level":"error","url":"https://www.google.com/sorry/index?continue=https://www.google.com/maps"}'


def test_block_in_log():
    assert "sorry" in gosom.block_in_log("starting\n" + SORRY_LOG + "\ndone")
    assert gosom.block_in_log('{"message":"Our systems have detected unusual traffic"}')
    assert gosom.block_in_log('{"status":429}')
    assert gosom.block_in_log("scrapemate exited\nfound 0 results") is None


def test_mask_proxy():
    assert gosom.mask_proxy("http://user:secret@proxy.example:8080") == "http://user:***@proxy.example:8080"
    assert gosom.mask_proxy("socks5://proxy.example:1080") == "socks5://proxy.example:1080"
    assert gosom.mask_proxy(None) is None


async def test_empty_search_with_block_in_log_raises(scraping, monkeypatch, tmp_path):
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, [], stderr=SORRY_LOG))

    async def no_probe(url, proxy=None):
        raise AssertionError("the log already shows the block; no probe needed")

    monkeypatch.setattr(gosom, "probe_block", no_probe)
    with pytest.raises(gosom.GoogleBlockedError) as err:
        await gosom.scrape_places({"query": "dentist in Mesa", "max": 5, "lang": "en"})
    assert err.value.query == "dentist in Mesa"
    assert err.value.proxy is None and "no proxy" in str(err.value)
    assert err.value.url.startswith("https://www.google.com/maps/search/dentist%20in%20Mesa")


async def test_empty_search_probe_finds_block(scraping, monkeypatch, tmp_path):
    monkeypatch.setattr(gosom.proxy_manager, "_proxies", ["http://u:secret@proxy:8080"])
    monkeypatch.setattr(config.proxy, "urls", ["http://u:secret@proxy:8080"])
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, []))
    seen = {}

    async def probe(url, proxy=None):
        seen["proxy"] = proxy
        return "redirected to Google's /sorry/ captcha page"

    monkeypatch.setattr(gosom, "probe_block", probe)
    with pytest.raises(gosom.GoogleBlockedError) as err:
        await gosom.scrape_places({"query": "q", "max": 5, "lang": "en"})
    assert seen["proxy"] == "http://u:secret@proxy:8080"  # probed through the same proxy
    assert err.value.proxy == "http://u:***@proxy:8080"   # but never shown with its password
    assert "secret" not in str(err.value)


async def test_empty_search_not_blocked_is_just_empty(scraping, monkeypatch, tmp_path):
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, []))

    async def probe(url, proxy=None):
        return None

    monkeypatch.setattr(gosom, "probe_block", probe)
    assert (await gosom.scrape_places({"query": "q", "max": 5, "lang": "en"}))["places"] == []


async def test_results_mean_not_blocked(scraping, monkeypatch, tmp_path):
    """A block sign in the log doesn't matter when the search returned results."""
    monkeypatch.setenv("MAPO_GOSOM_BIN", _fake_gosom(tmp_path, [RECORD], stderr=SORRY_LOG))
    result = await gosom.scrape_places({"query": "q", "max": 5, "lang": "en"})
    assert len(result["places"]) == 1


@pytest.mark.parametrize("status, headers, body, expected", [
    (302, {"location": "https://www.google.com/sorry/index?continue=x"}, "", "/sorry/"),
    (429, {}, "", "429"),
    (200, {}, "<html>Our systems have detected unusual traffic</html>", "unusual traffic"),
    (200, {}, "<html>maps</html>", None),
])
async def test_probe_block(monkeypatch, status, headers, body, expected):
    real_client = gosom.httpx.AsyncClient

    def client(**kwargs):
        kwargs.pop("proxy", None)
        transport = gosom.httpx.MockTransport(lambda req: gosom.httpx.Response(status, headers=headers, text=body))
        return real_client(transport=transport, **kwargs)

    monkeypatch.setattr(gosom.httpx, "AsyncClient", client)
    result = await gosom.probe_block("https://www.google.com/maps/search/q")
    assert (result is None) if expected is None else (expected in result)


async def test_probe_network_error_is_not_a_block(monkeypatch):
    real_client = gosom.httpx.AsyncClient

    def client(**kwargs):
        kwargs.pop("proxy", None)

        def fail(req):
            raise gosom.httpx.ConnectError("no route", request=req)

        return real_client(transport=gosom.httpx.MockTransport(fail), **kwargs)

    monkeypatch.setattr(gosom.httpx, "AsyncClient", client)
    assert await gosom.probe_block("https://www.google.com/maps/search/q") is None
