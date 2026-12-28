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


class SlotBusy(OXRError):
    """Another task is still unfinished on a backend that allows only one at a time.
    Nothing was uploaded."""


class _Busy(Exception):
    """The service asked us to slow down (HTTP 429, or SoMark codes 1101/1124/1133)."""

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
# 1133: SoMark's free API allows one unfinished task per IP address (email, 28 Dec 2026).
BUSY_CODES = {1101, 1124, 1133}

# SoMark's docs list lowercase statuses, but the live free API answers 'SUCCESS'.
# Compare case-insensitively and accept common synonyms, so a wording change on
# the service side can't leave us polling a finished task until the timeout.
DONE_STATUSES = {"success", "succeeded", "completed", "complete", "done", "finished"}
FAILED_STATUSES = {"failed", "failure", "fail", "error", "cancelled", "canceled"}


def _status(data: dict) -> str:
    return str(data.get("status") or "").strip().lower()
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
        # One upload at a time: SoMark asks free-API users to wait for the current
        # task to finish before sending another, and it keeps paid quotas predictable.
        self._one_at_a_time = anyio.Lock()
        # Tasks submitted but not yet seen to finish, with when they were submitted.
        # On a backend that allows one unfinished task per IP, a new upload waits
        # for these first instead of being turned away with code 1133.
        self._unfinished: dict[str, float] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.settings.base_url,
            timeout=httpx.Timeout(self.settings.timeout, connect=20),
            transport=self._transport,
        )

    def _form(self, options: ParseOptions) -> dict:
        return {"api_key": self.settings.api_key, **options.form_fields()}

    def _deadline(self, seconds: float | None = None) -> float:
        return time.monotonic() + (self.settings.timeout if seconds is None else seconds)

    def _transport_error(self, error: Exception) -> OXRError:
        where = self.settings.backend.label
        if isinstance(error, httpx.TimeoutException):
            return OXRError(
                f"{where} did not answer within {self.settings.timeout:.0f}s. "
                "Raise OXR_TIMEOUT for long documents."
            )
        return OXRError(f"Could not reach {where} at {self.settings.base_url}: {error}")

    async def parse(self, data: bytes, file_name: str, options: ParseOptions) -> dict:
        """Parse one document and wait for it. Returns {"result": {...}, "metadata": {...}}."""
        if self.settings.mode == "sync":
            files = {"file": (file_name, data, "application/octet-stream")}
            try:
                async with self._one_at_a_time:
                    if self.settings.backend.one_task_at_a_time:
                        await self._wait_for_slot(self.settings.timeout)
                    async with self._client() as client:
                        body = await self._post(client, "/parse/sync", self._form(options), files, self._deadline())
            except httpx.RequestError as error:
                raise self._transport_error(error) from None
            return self._result(body)
        task_id = await self.submit(data, file_name, options)
        parsed = await self.wait(task_id, self.settings.timeout)
        if parsed is None:
            raise OXRError(f"Task {task_id} was not finished after {self.settings.timeout:.0f}s")
        return parsed

    async def submit(self, data: bytes, file_name: str, options: ParseOptions,
                     slot_wait: float | None = None) -> str:
        """Upload a document as an async task and return its task_id.

        On a backend that allows one unfinished task at a time, this first waits up
        to slot_wait seconds (default: the whole timeout) for earlier tasks to
        finish, and raises SlotBusy if they haven't."""
        files = {"file": (file_name, data, "application/octet-stream")}
        try:
            async with self._one_at_a_time:
                if self.settings.backend.one_task_at_a_time:
                    await self._wait_for_slot(self.settings.timeout if slot_wait is None else slot_wait)
                async with self._client() as client:
                    body = await self._post(client, "/parse/async", self._form(options), files, self._deadline())
        except httpx.RequestError as error:
            raise self._transport_error(error) from None
        task_id = body.get("task_id")
        if not task_id:
            raise OXRError("The parsing service accepted the upload but returned no task_id")
        self._unfinished[task_id] = time.monotonic()
        return task_id

    async def _wait_for_slot(self, seconds: float) -> None:
        """Wait until no task this client submitted is still unfinished. Checking a
        task's status doesn't start a new task, so it is allowed meanwhile."""
        deadline = self._deadline(seconds)
        stale = time.monotonic() - self.settings.timeout
        for task_id, submitted in list(self._unfinished.items()):
            if submitted < stale:
                self._unfinished.pop(task_id, None)  # long gone or stuck; let the service decide
        async with self._client() as client:
            while self._unfinished:
                task_id = next(iter(self._unfinished))
                check = {"task_id": task_id, "api_key": self.settings.api_key}
                try:
                    data = await self._post(client, "/parse/async_check", check, None, self._deadline())
                except OXRError:
                    self._unfinished.pop(task_id, None)  # unknown or expired task
                    continue
                status = _status(data)
                if status in DONE_STATUSES or status in FAILED_STATUSES or (data.get("result") or {}).get("outputs"):
                    self._unfinished.pop(task_id, None)
                    continue
                if time.monotonic() + self.settings.poll_interval > deadline:
                    raise SlotBusy(
                        f"{self.settings.backend.label} parses one document at a time from this "
                        "address, and another document is still being parsed. Try again in a minute or two."
                    )
                await anyio.sleep(self.settings.poll_interval)

    async def wait(self, task_id: str, seconds: float) -> dict | None:
        """Poll a task for up to `seconds`. Returns the parsed result, or None if it
        is still queued or running when the time is up."""
        check = {"task_id": task_id, "api_key": self.settings.api_key}
        deadline = self._deadline(seconds)
        try:
            async with self._client() as client:
                while True:
                    data = await self._post(client, "/parse/async_check", check, None, self._deadline())
                    status = _status(data)
                    if status in DONE_STATUSES or (data.get("result") or {}).get("outputs"):
                        self._unfinished.pop(task_id, None)
                        return self._result(data)
                    if status in FAILED_STATUSES:
                        self._unfinished.pop(task_id, None)
                        raise OXRError(f"The service could not parse the document: {data.get('error') or status}")
                    if time.monotonic() + self.settings.poll_interval > deadline:
                        return None
                    await anyio.sleep(self.settings.poll_interval)
        except httpx.RequestError as error:
            raise self._transport_error(error) from None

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

    @staticmethod
    def _result(data: dict) -> dict:
        result = data.get("result") or {}
        if "outputs" not in result:
            raise OXRError("The parsing service's response had no outputs")
        return {"result": result, "metadata": data.get("metadata") or {}}
