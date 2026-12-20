"""Verify the curl proxy transport without opening a network connection."""

import base64
import json

import pytest

from scripts.ny27_art import platform
from scripts.ny27_art.manifest import MODEL, club_jobs

_PROXY = "socks5h://127.0.0.1:9090"
_TEST_CREDENTIAL = "test-only"


def test_proxy_generation_uses_json_and_disables_proxy_bypass():
    args = platform._curl_arguments(club_jobs()[0], _PROXY)
    assert args[:2] == ["curl.exe", "--disable"]
    assert args[args.index("--proxy") + 1] == _PROXY
    assert args[args.index("--noproxy") + 1] == ""
    assert json.loads(args[args.index("--json") + 1])["model"] == MODEL
    assert args[-1] == "https://api.openai.com/v1/images/generations"


def test_proxy_edits_use_literal_fields_and_attach_all_references():
    job = club_jobs()[-1]
    args = platform._curl_arguments(job, _PROXY)
    assert args[-1] == "https://api.openai.com/v1/images/edits"
    assert args[args.index("--form-string") + 1] == f"model={MODEL}"
    uploads = [args[i + 1] for i, arg in enumerate(args) if arg == "-F"]
    assert uploads == [f"image[]=@{path.as_posix()};type=image/png" for path in job.references]


@pytest.mark.parametrize("status", [200, 403])
def test_proxy_response_and_stdin_only_authentication(tmp_path, monkeypatch, status):
    class Process:
        returncode = 0

        async def communicate(self, config):
            assert config == b'header = "Authorization: Bearer test-only"\n'
            body = (
                {"data": [{"b64_json": base64.b64encode(b"png").decode()}]}
                if status == 200
                else {"error": {"code": "model_not_found", "message": _TEST_CREDENTIAL}}
            )
            return f"{json.dumps(body)}\n{status}".encode(), None

    async def create_process(*args, **kwargs):
        assert all(_TEST_CREDENTIAL not in arg for arg in args)
        assert "OPENAI_API_KEY" not in kwargs["env"]
        return Process()

    monkeypatch.setattr(platform.asyncio, "create_subprocess_exec", create_process)
    monkeypatch.setenv("OPENAI_API_KEY", _TEST_CREDENTIAL)
    monkeypatch.setenv("NY27_OPENAI_PROXY", _PROXY)
    if status == 200:
        assert platform.generate(club_jobs()[0], tmp_path) == b"png"
    else:
        with pytest.raises(ValueError, match=r"HTTP 403 \(model_not_found\)$"):
            platform.generate(club_jobs()[0], tmp_path)
