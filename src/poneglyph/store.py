"""On-disk cache of parsed documents, so a file is only sent to OXR once."""

import hashlib
import json
import os
import tempfile
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .client import ParseOptions


def document_id(data: bytes, options: ParseOptions, backend: str = "") -> str:
    """Same file, same options, same service -> same id. Different services can
    return different results, so each gets its own cache entry."""
    digest = hashlib.sha256(data)
    digest.update(json.dumps({**asdict(options), "backend": backend}, sort_keys=True).encode())
    return digest.hexdigest()[:12]


class DocumentStore:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, doc_id: str) -> Path:
        # doc_id comes from the model; keep it from escaping the cache dir
        if not (len(doc_id) == 12 and all(c in "0123456789abcdef" for c in doc_id)):
            raise KeyError(doc_id)
        return self.root / f"{doc_id}.json"

    def get(self, doc_id: str) -> dict | None:
        try:
            path = self._path(doc_id)
        except KeyError:
            return None
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, doc_id: str, source: str, options: ParseOptions, parsed: dict, backend=None) -> dict:
        outputs = parsed["result"]["outputs"]
        record = {
            "doc_id": doc_id,
            "file_name": parsed["result"].get("file_name") or Path(source).name,
            "source": source,
            "options": asdict(options),
            "backend": {"kind": backend.kind, "label": backend.label, "data_notice": backend.data_notice}
            if backend else None,
            "parsed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "metadata": parsed.get("metadata", {}),
            "markdown": outputs.get("markdown", ""),
            "pages": (outputs.get("json") or {}).get("pages", []),
        }
        self.root.mkdir(parents=True, exist_ok=True)
        # write then rename, so a crash never leaves half a JSON file behind
        fd, tmp = tempfile.mkstemp(dir=self.root, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh, ensure_ascii=False)
        os.replace(tmp, self._path(doc_id))
        return record

    # A task submitted to the service but not finished yet. Kept on disk so the next
    # parse_document call for the same file picks it up instead of uploading again.
    def _pending_path(self, doc_id: str) -> Path:
        return self._path(doc_id).parent / "pending" / f"{doc_id}.json"

    def get_pending(self, doc_id: str) -> dict | None:
        try:
            return json.loads(self._pending_path(doc_id).read_text(encoding="utf-8"))
        except (KeyError, OSError, ValueError):
            return None

    def put_pending(self, doc_id: str, task_id: str, backend_kind: str) -> dict:
        entry = {"task_id": task_id, "backend": backend_kind, "submitted_at": time.time()}
        path = self._pending_path(doc_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry), encoding="utf-8")
        return entry

    def drop_pending(self, doc_id: str) -> None:
        try:
            self._pending_path(doc_id).unlink()
        except (KeyError, OSError):
            pass

    def all(self) -> list[dict]:
        if not self.root.exists():
            return []
        records = []
        for path in sorted(self.root.glob("*.json")):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue  # skip anything unreadable rather than failing the listing
        return sorted(records, key=lambda r: r.get("parsed_at", ""), reverse=True)
