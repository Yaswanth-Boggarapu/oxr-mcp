"""Where documents are parsed, and what each service allows.

Three backends share one API shape (SoMark's /parse endpoints), so only the URL,
the key, the limits and the data notice differ:

  oxr-free     SoMark's free OXR API. No key. 10 MB and 20 pages per request.
  somark       SoMark's paid parsing service. Needs an sk- key. 200 MB, 300 pages.
  self-hosted  Your own OXR server. Limits are whatever your server allows.

The limits and retention terms below come from SoMark (emails to the developer,
24 and 28 Dec 2026, and docs.somark.ai). Update them here if SoMark changes them.
"""

from dataclasses import dataclass
from urllib.parse import urlparse

FREE_API = "https://free-oxr.somark.ai/api/v1"
SOMARK_API = "https://somark.ai/api/v1"
FREE_API_HOSTS = {"free-oxr.somark.ai", "free-oxr.somark.cn"}

MB = 1024 * 1024


@dataclass(frozen=True)
class Backend:
    kind: str  # oxr-free | somark | self-hosted
    label: str
    max_bytes: int
    max_pages: int | None
    data_notice: str
    min_poll_interval: float = 0.0
    # SoMark's free API allows one unfinished task per IP address (code 1133 otherwise).
    one_task_at_a_time: bool = False


OXR_FREE = Backend(
    kind="oxr-free",
    label="SoMark's free OXR API",
    max_bytes=10 * MB,
    max_pages=20,
    data_notice=(
        "This document was sent to SoMark's free OXR API. SoMark deletes documents "
        "within 30 days, except ones it selects to train and improve OXR, which it may "
        "keep longer. For confidential documents, self-host OXR or use a SoMark API key. "
        "SoMark does not guarantee the free API's stability or speed."
    ),
    one_task_at_a_time=True,
)

SOMARK = Backend(
    kind="somark",
    label="SoMark's parsing service",
    max_bytes=200 * MB,
    max_pages=300,
    data_notice=(
        "This document was sent to SoMark's paid parsing service under your SoMark "
        "account. SoMark states that it never uses customer documents for training."
    ),
    min_poll_interval=3.0,  # SoMark asks for 3 to 5 seconds between status checks
)

SELF_HOSTED = Backend(
    kind="self-hosted",
    label="your OXR server",
    max_bytes=200 * MB,
    max_pages=None,
    data_notice="This document was sent only to the OXR server you configured.",
)


def pick(oxr_url: str | None, somark_key: str | None, somark_url: str | None = None) -> tuple[Backend, str]:
    """Choose the backend and its base URL from the user's settings.

    A SoMark key wins, because setting one is an explicit choice to use SoMark's
    paid service (somark_url lets you use the somark.cn mirror). Otherwise the
    OXR URL decides: SoMark's free API hosts mean oxr-free, anything else is a
    server the user runs.
    """
    if somark_key:
        return SOMARK, somark_url or SOMARK_API
    url = oxr_url or FREE_API
    return (OXR_FREE if _host(url) in FREE_API_HOSTS else SELF_HOSTED), url


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()
