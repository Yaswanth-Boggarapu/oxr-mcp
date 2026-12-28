"""The client against a scripted transport: busy signals, retries and SoMark error codes."""

import json

import anyio
import httpx2 as httpx
import pytest

from poneglyph.backends import OXR_FREE, SOMARK
from poneglyph.client import OXRClient, OXRError, ParseOptions
from poneglyph.config import Settings

OK_RESULT = {"file_name": "a.pdf", "outputs": {"markdown": "# A", "json": {"pages": []}}}


def _settings(backend=OXR_FREE):
    return Settings(backend=backend, base_url="http://svc/api/v1", api_key="k", mode="async",
                    timeout=30, poll_interval=0, cache_dir=None)


def _scripted(responses):
    """Answer requests in order from a list of (status, body, headers)."""
    calls = []

    def handler(request):
        calls.append(request.url.path)
        status, body, headers = responses.pop(0)
        return httpx.Response(status, json=body, headers=headers or {})

    return httpx.MockTransport(handler), calls


def _ok(data):
    return (200, {"code": 0, "message": "ok", "data": data}, None)


def _parse(client):
    return anyio.run(client.parse, b"%PDF", "a.pdf", ParseOptions())


def test_waits_and_retries_on_http_429_then_succeeds():
    transport, calls = _scripted([
        (429, {"detail": "busy"}, {"Retry-After": "0"}),
        _ok({"task_id": "t1"}),
        _ok({"status": "processing"}),
        _ok({"status": "success", "result": OK_RESULT}),
    ])
    out = _parse(OXRClient(_settings(), transport, backoff=(0, 0)))
    assert out["result"]["outputs"]["markdown"] == "# A"
    assert calls.count("/api/v1/parse/async") == 2


def test_retries_somark_rate_limit_codes_during_polling():
    transport, _ = _scripted([
        _ok({"task_id": "t1"}),
        (200, {"code": 1124, "message": "QPS limit exceeded", "data": None}, None),
        _ok({"status": "success", "result": OK_RESULT}),
    ])
    assert _parse(OXRClient(_settings(SOMARK), transport, backoff=(0,)))["result"]["file_name"] == "a.pdf"


def test_gives_up_with_a_clear_message_when_always_busy():
    transport, calls = _scripted([(429, {"detail": "busy"}, None)] * 3)
    with pytest.raises(OXRError, match="free OXR API is busy.*3 tries"):
        _parse(OXRClient(_settings(), transport, backoff=(0, 0)))
    assert len(calls) == 3


@pytest.mark.parametrize("code,expected", [
    (1107, "rejected the API key"),
    (1108, "no active plan"),
    (1123, "no pages left"),
    (9999, "weird failure"),
])
def test_somark_error_codes_are_explained(code, expected):
    transport, _ = _scripted([(200, {"code": code, "message": "weird failure", "data": None}, None)])
    with pytest.raises(OXRError, match=expected):
        _parse(OXRClient(_settings(SOMARK), transport, backoff=()))


def test_sends_documented_element_formats():
    fields = ParseOptions(table_format="markdown").form_fields()
    assert json.loads(fields["element_formats"]) == {"table": "markdown", "formula": "latex", "image": "url"}


@pytest.mark.parametrize("word", ["SUCCESS", "success", "Succeeded", "COMPLETED"])
def test_finished_status_is_recognised_in_any_case(word):
    """Regression: the live free API says 'SUCCESS'; we used to poll it until the timeout."""
    transport, calls = _scripted([_ok({"task_id": "t1"}), _ok({"status": word, "result": OK_RESULT})])
    assert _parse(OXRClient(_settings(), transport))["result"]["file_name"] == "a.pdf"
    assert calls.count("/api/v1/parse/async_check") == 1


def test_result_with_outputs_counts_as_done_whatever_the_status_says():
    transport, _ = _scripted([_ok({"task_id": "t1"}), _ok({"status": "ok?", "result": OK_RESULT})])
    assert _parse(OXRClient(_settings(), transport))["result"]["file_name"] == "a.pdf"


def test_failed_status_in_capitals_raises():
    transport, _ = _scripted([_ok({"task_id": "t1"}), _ok({"status": "FAILED", "error": "bad scan"})])
    with pytest.raises(OXRError, match="bad scan"):
        _parse(OXRClient(_settings(), transport))


def test_wait_returns_none_while_still_running():
    transport, _ = _scripted([_ok({"status": "PROCESSING"})] * 50)
    s = _settings()
    client = OXRClient(Settings(**{**s.__dict__, "poll_interval": 0.01}), transport)
    assert anyio.run(client.wait, "t1", 0.05) is None


# ---- SoMark's free API: one unfinished task per IP address (email, 28 Dec 2026)

def test_code_1133_is_treated_as_busy_and_retried():
    transport, calls = _scripted([
        (429, {"code": 1133, "message": "Too many unfinished tasks"}, None),
        _ok({"task_id": "t1"}),
        _ok({"status": "success", "result": OK_RESULT}),
    ])
    out = _parse(OXRClient(_settings(SOMARK), transport, backoff=(0, 0)))
    assert out["result"]["outputs"]["markdown"] == "# A"
    assert calls.count("/api/v1/parse/async") == 2


def test_free_api_waits_for_the_previous_task_before_uploading():
    transport, calls = _scripted([
        _ok({"task_id": "t1"}),                 # first upload
        _ok({"status": "processing"}),          # second upload: t1 still running
        _ok({"status": "SUCCESS", "result": OK_RESULT}),  # t1 finished
        _ok({"task_id": "t2"}),                 # only now is the second file uploaded
    ])
    client = OXRClient(_settings(), transport, backoff=(0, 0))

    async def run():
        assert await client.submit(b"%PDF", "a.pdf", ParseOptions()) == "t1"
        assert await client.submit(b"%PDF", "b.pdf", ParseOptions()) == "t2"

    anyio.run(run)
    assert calls == ["/api/v1/parse/async", "/api/v1/parse/async_check",
                     "/api/v1/parse/async_check", "/api/v1/parse/async"]


def test_free_api_gives_up_politely_when_the_previous_task_is_still_running():
    from poneglyph.client import SlotBusy

    transport, calls = _scripted([_ok({"task_id": "t1"}), _ok({"status": "processing"})])
    client = OXRClient(_settings(), transport, backoff=(0, 0))

    async def run():
        await client.submit(b"%PDF", "a.pdf", ParseOptions())
        with pytest.raises(SlotBusy, match="one document at a time"):
            await client.submit(b"%PDF", "b.pdf", ParseOptions(), slot_wait=0)

    anyio.run(run)
    assert calls.count("/api/v1/parse/async") == 1  # the second file was never uploaded


def test_paid_api_does_not_wait_for_earlier_tasks():
    transport, calls = _scripted([_ok({"task_id": "t1"}), _ok({"task_id": "t2"})])
    client = OXRClient(_settings(SOMARK), transport, backoff=(0, 0))

    async def run():
        await client.submit(b"%PDF", "a.pdf", ParseOptions())
        await client.submit(b"%PDF", "b.pdf", ParseOptions())

    anyio.run(run)
    assert calls == ["/api/v1/parse/async", "/api/v1/parse/async"]
