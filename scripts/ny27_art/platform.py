"""Send a single image request to OpenAI Platform."""

import asyncio
import base64
import json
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

    proxy = os.environ.get("NY27_OPENAI_PROXY", "").strip()
    if proxy:
        response = asyncio.run(_proxy_request(job, root, credential, proxy))
    else:
        response = _direct_request(job, root, credential)
    return _decode(response, credential)


def _direct_request(job: ImageJob, root: Path, credential: str) -> httpx.Response:
    with httpx.Client(
        headers={"Authorization": f"Bearer {credential}"},
        timeout=httpx.Timeout(600, connect=20),
        trust_env=False,
    ) as client:
        try:
            return _request(client, job, root, image_fields(job))
        except httpx.RequestError as exc:
            raise ValueError(
                f"OpenAI image request transport failed ({type(exc).__name__})"
            ) from None


async def _proxy_request(job: ImageJob, root: Path, credential: str, proxy: str) -> httpx.Response:
    config = f"header = {json.dumps(f'Authorization: Bearer {credential}')}\n"
    env = {name: value for name, value in os.environ.items() if name.upper() != "OPENAI_API_KEY"}
    try:
        process = await asyncio.create_subprocess_exec(
            *_curl_arguments(job, proxy),
            cwd=root,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        raise ValueError("curl.exe could not start for the OpenAI proxy request") from None
    result, _ = await process.communicate(config.encode("utf-8"))
    if process.returncode:
        raise ValueError(f"OpenAI image request transport failed (curl exit {process.returncode})")
    body, _, status = result.rpartition(b"\n")
    if not re.fullmatch(rb"[1-5][0-9]{2}", status):
        raise ValueError("OpenAI image request returned no HTTP status")
    return httpx.Response(int(status), content=body)


def _curl_arguments(job: ImageJob, proxy: str) -> list[str]:
    arguments = [
        "curl.exe",
        "--disable",
        "--silent",
        "--noproxy",
        "",
        "--proxy",
        proxy,
        "--connect-timeout",
        "20",
        "--max-time",
        "600",
        "--config",
        "-",
        "--write-out",
        "\n%{http_code}",
    ]
    fields = image_fields(job)
    if not job.references:
        return [*arguments, "--json", json.dumps(fields), f"{_API}/generations"]
    for key, value in fields.items():
        arguments.extend(("--form-string", f"{key}={value}"))
    for reference in job.references:
        arguments.extend(("-F", f"image[]=@{reference.as_posix()};type=image/png"))
    return [*arguments, f"{_API}/edits"]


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
