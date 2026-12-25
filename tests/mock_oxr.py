"""A stand-in for the OXR API that returns OXR's real response shape.

It checks the request the same way OXR's routes do, so a wrong field name or a
missing api_key fails here the way it would against the real service.
"""

import json
import uuid

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

TABLE_HTML = (
    "<table><tr><th rowspan=\"2\">Model</th><th colspan=\"2\">Score</th></tr>"
    "<tr><th>OCR</th><th>Layout</th></tr>"
    "<tr><td>OXR</td><td>91.2</td><td>88.4</td></tr>"
    "<tr><td>Baseline</td><td>74.0</td><td>69.1</td></tr></table>"
)

PAGES = [
    {
        "page_num": 0,
        "page_size": {"w": 1000, "h": 1400},
        "merge_content_from_pre_page": False,
        "blocks": [
            {"idx": 0, "type": "Title", "bbox": [100, 80, 900, 130], "content": "# Layout-Aware Retrieval", "format": "markdown"},
            {"idx": 1, "type": "Text", "bbox": [100, 160, 480, 600], "content": "We study retrieval over parsed documents. Data retention policies apply.", "format": "markdown"},
            {"idx": 2, "type": "Formula", "bbox": [100, 620, 480, 680], "content": r"E = mc^2\tag{1}", "format": "latex"},
            {"idx": 3, "type": "Caption", "bbox": [520, 160, 900, 190], "content": "Table 1: Parsing accuracy.", "format": "markdown"},
            {"idx": 4, "type": "Table", "bbox": [520, 200, 900, 500], "content": TABLE_HTML, "format": "html"},
        ],
    },
    {
        "page_num": 1,
        "page_size": {"w": 1000, "h": 1400},
        "merge_content_from_pre_page": False,
        "blocks": [
            {"idx": 0, "type": "Title", "bbox": [100, 80, 900, 130], "content": "## Method", "format": "markdown"},
            {"idx": 1, "type": "Picture", "bbox": [100, 160, 900, 700], "content": "![](outputs/paper/imgs/1_1.png)", "format": "markdown"},
            {"idx": 2, "type": "Code Block", "bbox": [100, 720, 900, 900], "content": "```python\nprint('hi')\n```", "format": "markdown"},
        ],
    },
]

MARKDOWN = (
    "# Layout-Aware Retrieval\n\nWe study retrieval over parsed documents. "
    "Data retention policies apply.\n\n$$\nE = mc^2\\tag{1}\n$$\n\n"
    "Table 1: Parsing accuracy.\n\n" + TABLE_HTML + "\n\n## Method\n\n"
    "![](outputs/paper/imgs/1_1.png)\n\n```python\nprint('hi')\n```"
)

TASKS: dict[str, dict] = {}
CALLS = {"parse": 0, "busy": 0, "download": 0}
SEEN: dict[str, int] = {}  # submissions per file name, to simulate "busy once, then OK"


def _error(message: str, code: int = 1133) -> JSONResponse:
    return JSONResponse({"code": code, "message": message, "data": None})


async def _validated_upload(request: Request):
    form = await request.form()
    upload = form.get("file")
    if upload is None or not form.get("api_key"):
        return None, _error("file and api_key are required")
    if sorted(form.getlist("output_formats")) != ["json", "markdown"]:
        return None, _error(f"unexpected output_formats {form.getlist('output_formats')}")
    json.loads(form["feature_config"])
    formats = json.loads(form["element_formats"])
    if formats.get("table") not in {"html", "markdown"}:
        return None, _error("bad table format")
    CALLS["parse"] += 1
    return upload.filename, None


def _result(file_name: str) -> dict:
    return {
        "file_name": file_name,
        "outputs": {"json": {"pages": PAGES}, "markdown": MARKDOWN},
    }


async def parse_sync(request: Request):
    name, err = await _validated_upload(request)
    if err:
        return err
    return JSONResponse({
        "code": 0, "message": "ok", "warnings": [],
        "data": {"task_id": str(uuid.uuid4()), "error": None, "result": _result(name),
                 "metadata": {"page_num": 2, "processing_time_ms": 1234}},
    })


def _simulated_failure(name: str):
    """File names trigger the service behaviours the client must handle."""
    SEEN[name] = SEEN.get(name, 0) + 1
    if "busy429" in name and SEEN[name] == 1:
        CALLS["busy"] += 1
        return JSONResponse({"detail": "Too Many Requests"}, status_code=429, headers={"Retry-After": "0"})
    if "busy1101" in name and SEEN[name] == 1:
        CALLS["busy"] += 1
        return _error("Parsing requests too frequent", code=1101)
    if "alwaysbusy" in name:
        return JSONResponse({"detail": "Too Many Requests"}, status_code=429, headers={"Retry-After": "0"})
    if "quota" in name:
        return _error("Insufficient remaining pages", code=1123)
    if "badkey" in name:
        return _error("Invalid API key", code=1107)
    return None


async def parse_async(request: Request):
    name, err = await _validated_upload(request)
    if err:
        return err
    failure = _simulated_failure(name)
    if failure is not None:
        return failure
    task_id = str(uuid.uuid4())
    TASKS[task_id] = {"name": name, "checks": 0}
    return JSONResponse({"code": 0, "message": "ok", "warnings": [],
                         "data": {"task_id": task_id, "status": "QUEUING"}})


async def async_check(request: Request):
    form = await request.form()
    task = TASKS.get(form.get("task_id"))
    if task is None:
        return _error(f"Task not found: {form.get('task_id')}")
    task["checks"] += 1
    base = {"record_id": None, "task_id": form["task_id"], "file_name": task["name"], "metadata": {}}
    # The live free API answers in capitals ('SUCCESS'), unlike SoMark's docs; mirror it.
    finish_after = 8 if "slow" in task["name"] else 2
    if task["checks"] < finish_after:  # still running
        data = {**base, "status": "PROCESSING", "result": None, "error": None}
    elif "broken" in task["name"]:
        data = {**base, "status": "FAILED", "result": None,
                "error": "Unable to decode document into valid page images."}
    else:
        data = {**base, "status": "SUCCESS", "result": _result(task["name"]), "error": None,
                "metadata": {"page_num": 2, "processing_time_ms": 1234}}
    return JSONResponse({"code": 0, "message": "ok", "warnings": [], "data": data})


async def download(request: Request):
    from starlette.responses import Response
    CALLS["download"] += 1
    name = request.path_params.get("name", "report")
    return Response(b"%PDF-1.7 served over http " + name.encode(), media_type="application/pdf")


app = Starlette(routes=[
    Route("/files/{name}", download, methods=["GET"]),
    Route("/api/v1/parse/sync", parse_sync, methods=["POST"]),
    Route("/api/v1/parse/async", parse_async, methods=["POST"]),
    Route("/api/v1/parse/async_check", async_check, methods=["POST"]),
])
