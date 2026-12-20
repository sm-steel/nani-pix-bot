"""Send a single image request to OpenAI Platform."""

import base64
import os
import re
from pathlib import Path

import httpx

from .manifest import MODEL, ImageJob

_API = "https://api.openai.com/v1/images"


def image_fields(job: ImageJob) -> dict[str, str]:
    """Return the common generation and edit request fields."""
    return {
        "model": MODEL,
        "prompt": job.prompt,
        "size": job.size,
        "quality": "high",
        "background": "transparent",
        "output_format": "png",
    }


def generate(job: ImageJob, root: Path) -> bytes:
    """Generate an image using the inherited Platform credential."""
    credential = os.environ.get("OPENAI_API_KEY", "").strip()
    if not credential:
        raise ValueError("OPENAI_API_KEY is missing from the process environment")

    fields = image_fields(job)
    with httpx.Client(
        headers={"Authorization": f"Bearer {credential}"},
        timeout=httpx.Timeout(600, connect=20),
        trust_env=False,
    ) as client:
        try:
            response = _request(client, job, root, fields)
        except httpx.RequestError as exc:
            raise ValueError(
                f"OpenAI image request transport failed ({type(exc).__name__})"
            ) from None
    return _decode(response, credential)


def _request(
    client: httpx.Client, job: ImageJob, root: Path, fields: dict[str, str]
) -> httpx.Response:
    if not job.references:
        return client.post(f"{_API}/generations", json=fields)

    files = [
        ("image[]", (reference.name, (root / reference).read_bytes(), "image/png"))
        for reference in job.references
    ]
    return client.post(f"{_API}/edits", data=fields, files=files)


def _decode(response: httpx.Response, credential: str) -> bytes:
    if not response.is_success:
        raise ValueError(_error_description(response, credential))
    try:
        return base64.b64decode(response.json()["data"][0]["b64_json"], validate=True)
    except (IndexError, KeyError, TypeError, ValueError):
        raise ValueError("OpenAI image response is missing valid PNG data") from None


def _error_description(response: httpx.Response, credential: str) -> str:
    try:
        code = response.json()["error"]["code"]
    except (KeyError, TypeError, ValueError):
        code = None
    error = f"OpenAI image request returned HTTP {response.status_code}"
    if isinstance(code, str) and credential not in code and re.fullmatch(r"[a-z0-9_]{1,60}", code):
        return f"{error} ({code})"
    return error
