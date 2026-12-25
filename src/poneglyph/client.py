"""Thin async client for the OXR / SoMark document parsing API.

OXR, SoMark's free OXR API and SoMark's paid service share one API
(docs.somark.ai/en/api-reference):
  POST /parse/sync         multipart upload, returns the result directly
  POST /parse/async        multipart upload, returns a task_id
  POST /parse/async_check  form(task_id), returns status and, on success, the result
Every response is {"code": 0, "message": ..., "data": {...}}; code != 0 is an error.
"""

import json
import time
from dataclasses import dataclass

import anyio
import httpx2 as httpx

from .config import Settings


class OXRError(RuntimeError):
    pass


class _Busy(Exception):
    """The service asked us to slow down (HTTP 429, or SoMark codes 1101/1124)."""

    def __init__(self, retry_after: float | None):
        self.retry_after = retry_after


# SoMark error codes worth explaining (docs.somark.ai/en/api-reference/errors).
SOMARK_ERRORS = {
    1107: "SoMark rejected the API key. Check that it starts with sk- and that your subscription is active.",
    1108: "Your SoMark account has no active plan. Buy or renew a plan at somark.ai.",
    1123: "Your SoMark plan has no pages left. Check your usage at somark.ai or wait for the monthly reset.",
    1104: "The parsing service doesn't support this file type.",
    1106: "The PDF is invalid or corrupted.",
    1118: "The file is larger than the service allows (200 MB for SoMark).",
    1132: "The file is over 200 MB or 300 pages. Split it before parsing.",
    1102: "The parsing task timed out on the service. Try again, or split the document.",
}
BUSY_CODES = {1101, 1124}
BACKOFF = (5, 10, 20, 30, 30, 30)  # seconds; the free API queues one task at a time


@dataclass(frozen=True)
class ParseOptions:
    keep_header_footer: bool = False
    table_format: str = "html"  # html | markdown

    def form_fields(self) -> dict:
        return {
            "output_formats": ["markdown", "json"],
            "feature_config": json.dumps({"keep_header_footer": self.keep_header_footer}),
            "element_formats": json.dumps(
                {"table": self.table_format, "formula": "latex", "image": "url"}
            ),
        }


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers.get("retry-after", "")))
    except ValueError:
        return None


def _unwrap(response: httpx.Response) -> dict:
    if response.status_code == 429:
        raise _Busy(_retry_after(response))
    try:
        body = response.json()
    except ValueError:
        raise OXRError(
            f"The parsing service returned HTTP {response.status_code} with a non-JSON body"
        ) from None
    code = body.get("code", 0)
    if code in BUSY_CODES:
        raise _Busy(None)
    if response.status_code >= 400 or code != 0:
        message = body.get("message") or body.get("detail") or "unknown error"
        hint = SOMARK_ERRORS.get(code)
        detail = f"{hint} ({message}, code {code})" if hint else f"{message} (HTTP {response.status_code}, code {code})"
        raise OXRError(detail)
    return body.get("data") or {}


class OXRClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None,
                 backoff: tuple[float, ...] = BACKOFF):
        self.settings = settings
        self._transport = transport  # tests inject a mock here
        self._backoff = backoff
        # One document at a time: SoMark asks free-API users to wait for the current
        # task to finish before sending another, and it keeps paid quotas predictable.
        self._one_at_a_time = anyio.Lock()

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.settings.base_url,
            timeout=httpx.Timeout(self.settings.timeout, connect=20),
            transport=self._transport,
        )

    async def parse(self, data: bytes, file_name: str, options: ParseOptions) -> dict:
        """Parse one document. Returns {"result": {...}, "metadata": {...}}."""
        form = {"api_key": self.settings.api_key, **options.form_fields()}
        files = {"file": (file_name, data, "application/octet-stream")}
        deadline = time.monotonic() + self.settings.timeout
        where = self.settings.backend.label

        try:
            async with self._one_at_a_time, self._client() as client:
                if self.settings.mode == "sync":
                    data = await self._post(client, "/parse/sync", form, files, deadline)
                    return self._result(data)
                return await self._parse_async(client, form, files, deadline)
        except httpx.TimeoutException:
            raise OXRError(
                f"{where} did not answer within {self.settings.timeout:.0f}s. "
                "Raise OXR_TIMEOUT for long documents."
            ) from None
        except httpx.RequestError as error:
            raise OXRError(f"Could not reach {where} at {self.settings.base_url}: {error}") from None

    async def _post(self, client, path, form, files, deadline) -> dict:
        """POST and unwrap, waiting and retrying while the service says it's busy."""
        for attempt, pause in enumerate((*self._backoff, None)):
            try:
                return _unwrap(await client.post(path, data=form, files=files))
            except _Busy as busy:
                wait = busy.retry_after if busy.retry_after is not None else pause
                if wait is None or time.monotonic() + wait > deadline:
                    raise OXRError(
                        f"{self.settings.backend.label} is busy and kept asking us to wait "
                        f"({attempt + 1} tries). Try again in a few minutes."
                    ) from None
                await anyio.sleep(wait)
        raise AssertionError("unreachable")

    async def _parse_async(self, client, form, files, deadline) -> dict:
        task_id = (await self._post(client, "/parse/async", form, files, deadline))["task_id"]
        check = {"task_id": task_id, "api_key": self.settings.api_key}

        while True:
            data = await self._post(client, "/parse/async_check", check, None, deadline)
            status = data.get("status")
            if status == "success":
                return self._result(data)
            if status == "failed":
                raise OXRError(f"The service could not parse the document: {data.get('error')}")
            if time.monotonic() > deadline:
                raise OXRError(
                    f"Task {task_id} still '{status}' after {self.settings.timeout:.0f}s"
                )
            await anyio.sleep(self.settings.poll_interval)

    @staticmethod
    def _result(data: dict) -> dict:
        result = data.get("result") or {}
        if "outputs" not in result:
            raise OXRError("The parsing service's response had no outputs")
        return {"result": result, "metadata": data.get("metadata") or {}}
