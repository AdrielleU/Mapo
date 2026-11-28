"""Tests for the Google captcha/block notification in backend.server."""
from backend import server
from backend.scrapers.gosom import GoogleBlockedError


def _setup(monkeypatch, settings_url="https://ntfy.sh/mapo-alerts"):
    sent, events, broadcasts = [], [], []

    async def fake_notify(**kwargs):
        sent.append(kwargs)
        return True

    async def fake_broadcast(job_id, message):
        broadcasts.append(message)

    monkeypatch.setattr(server, "send_notification_async", fake_notify)
    monkeypatch.setattr(server, "_broadcast", fake_broadcast)
    monkeypatch.setattr(server, "_fire_webhook", lambda job_id, event, count, results=None: events.append(event))
    monkeypatch.setattr(server, "_load_ui_settings", lambda: {"webhooks": {"error_url": settings_url}})
    monkeypatch.setitem(server._jobs, "job-1234567890", {"results": []})
    return sent, events, broadcasts


EXC = GoogleBlockedError("dentist in Mesa", "https://www.google.com/maps/search/dentist",
                         "http://u:***@proxy:8080", "redirected to Google's /sorry/ captcha page")


async def test_notifies_job_and_global_webhooks(monkeypatch):
    sent, events, broadcasts = _setup(monkeypatch)
    params = {"error_webhook_url": "https://hooks.slack.com/services/T/B/X"}
    await server._notify_blocked("job-1234567890", params, EXC, attempt=0, max_retries=2, retry_delay=30)

    assert [s["url"] for s in sent] == ["https://hooks.slack.com/services/T/B/X", "https://ntfy.sh/mapo-alerts"]
    msg = sent[0]["message"]
    assert "dentist in Mesa" in msg and "http://u:***@proxy:8080" in msg
    assert "retries in 30s (attempt 2 of 3)" in msg
    assert sent[0]["level"] == "warning"
    assert sent[0]["extra"]["blocked_url"] == "https://www.google.com/maps/search/dentist"
    assert events == ["task.blocked"]
    assert broadcasts[0]["type"] == "blocked"
    assert "captcha" in server._jobs["job-1234567890"]["error"]


async def test_same_url_notified_once_and_last_attempt(monkeypatch):
    sent, _, _ = _setup(monkeypatch, settings_url="https://ntfy.sh/same")
    params = {"error_webhook_url": "https://ntfy.sh/same"}
    await server._notify_blocked("job-1234567890", params, EXC, attempt=2, max_retries=2, retry_delay=30)
    assert len(sent) == 1
    assert "No retries left" in sent[0]["message"]


async def test_no_webhooks_configured_still_records_block(monkeypatch):
    sent, events, broadcasts = _setup(monkeypatch, settings_url="")
    await server._notify_blocked("job-1234567890", {}, EXC, attempt=0, max_retries=0, retry_delay=30)
    assert sent == []
    assert events == ["task.blocked"] and broadcasts
