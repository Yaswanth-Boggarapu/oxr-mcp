"""Thin async client for the OXR / SoMark document parsing API.

Endpoints (see oxr/server/routes.py in SoMarkAI/OXR):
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


@dataclass(frozen=True)
class ParseOptions:
    keep_header_footer: bool = False
    table_format: str = "html"  # html | markdown

    def form_fields(self) -> dict:
        return {
            "output_formats": ["markdown", "json"],
            "feature_config": json.dumps({"keep_header_footer": self.keep_header_footer}),
            "element_formats": json.dumps({"table": self.table_format}),
        }


def _unwrap(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        raise OXRError(
            f"OXR returned HTTP {response.status_code} with a non-JSON body"
        ) from None
    if response.status_code >= 400 or body.get("code", 0) != 0:
        message = body.get("message") or body.get("detail") or "unknown error"
        raise OXRError(f"OXR error (HTTP {response.status_code}): {message}")
    return body.get("data") or {}


class OXRClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport  # tests inject a mock here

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

        try:
            async with self._client() as client:
                if self.settings.mode == "sync":
                    resp = await client.post("/parse/sync", data=form, files=files)
                    return self._result(_unwrap(resp))
                return await self._parse_async(client, form, files)
        except httpx.TimeoutException:
            raise OXRError(
                f"OXR did not answer within {self.settings.timeout:.0f}s. "
                "Raise OXR_TIMEOUT for long documents."
            ) from None
        except httpx.RequestError as error:
            raise OXRError(f"Could not reach OXR at {self.settings.base_url}: {error}") from None

    async def _parse_async(self, client, form, files) -> dict:
        task_id = _unwrap(await client.post("/parse/async", data=form, files=files))["task_id"]
        deadline = time.monotonic() + self.settings.timeout
        check = {"task_id": task_id, "api_key": self.settings.api_key}

        while True:
            data = _unwrap(await client.post("/parse/async_check", data=check))
            status = data.get("status")
            if status == "success":
                return self._result(data)
            if status == "failed":
                raise OXRError(f"OXR could not parse the document: {data.get('error')}")
            if time.monotonic() > deadline:
                raise OXRError(
                    f"Task {task_id} still '{status}' after {self.settings.timeout:.0f}s"
                )
            await anyio.sleep(self.settings.poll_interval)

    @staticmethod
    def _result(data: dict) -> dict:
        result = data.get("result") or {}
        if "outputs" not in result:
            raise OXRError("OXR response had no outputs")
        return {"result": result, "metadata": data.get("metadata") or {}}
