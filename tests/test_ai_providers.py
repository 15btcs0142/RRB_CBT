"""Unit tests for OpenRouter API key parsing, failover order, and multimodal vision support."""

import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import core.ai_providers as ai_prov  # noqa: E402


def _clear_ai_env(monkeypatch):
    for var in (
        "HF_TOKEN",
        "HUGGINGFACE_API_KEY",
        "HF_API_KEY",
        "HF_MODEL",
        "HUGGINGFACE_MODEL",
        "OPENROUTER_API_KEY",
        "OPENROUTER_MODEL",
        "OPENROUTER_VISION_MODEL",
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "CLAUDE_API_KEY",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)


def test_get_ai_keys_reads_openrouter_from_base_dir(tmp_path, monkeypatch):
    """_get_ai_keys() parses OPENROUTER_API_KEY, OPENROUTER_MODEL, and OPENROUTER_VISION_MODEL from root env files."""
    _clear_ai_env(monkeypatch)
    monkeypatch.setattr(ai_prov, "BASE_DIR", str(tmp_path))

    (tmp_path / "apikey.env").write_text(
        "HF_TOKEN=hf_test_tok\n"
        "OPENROUTER_API_KEY=sk-or-test-123\n"
        "OPENROUTER_MODEL=openai/gpt-4o-mini\n"
        "OPENROUTER_VISION_MODEL=qwen/qwen2.5-vl-72b-instruct:free\n",
        encoding="utf-8",
    )

    keys = ai_prov._get_ai_keys()
    assert keys["hf_token"] == "hf_test_tok"
    assert keys["openrouter"] == "sk-or-test-123"
    assert keys["openrouter_model"] == "openai/gpt-4o-mini"
    assert keys["openrouter_vision_model"] == "qwen/qwen2.5-vl-72b-instruct:free"
    assert ai_prov.has_vision_provider_configured() is True
    assert ai_prov.has_any_ai_provider_configured() is True


def test_failover_order_hf_then_openrouter_then_gemini(monkeypatch):
    """When Hugging Face fails, OpenRouter runs before Gemini for both text and vision."""
    calls = []
    fake_keys = {
        "hf_token": "hf_k",
        "huggingface": "hf_k",
        "openrouter": "or_k",
        "openrouter_model": "",
        "openrouter_vision_model": "",
        "gemini": "gem_k",
        "deepseek": "ds_k",
        "openai": "",
        "claude": "",
        "hf_model": "",
    }
    monkeypatch.setattr(ai_prov, "_get_ai_keys", lambda: fake_keys)

    def mock_hf(prompt, api_key, image_b64=None, image_mime="image/jpeg", timeout=90):
        calls.append(("hf", bool(image_b64)))
        return None, "HF HTTP 503: Unavailable"

    def mock_openrouter(prompt, api_key, image_b64=None, image_mime="image/jpeg", timeout=90, vision_model="", text_model=""):
        calls.append(("openrouter", bool(image_b64)))
        return '{"ok": true}', "google/gemini-2.0-flash-exp:free", None

    def mock_gemini(*args, **kwargs):
        calls.append(("gemini", bool(kwargs.get("image_b64"))))
        return {"candidates": [{"content": {"parts": [{"text": "gemini"}]}}]}, None

    monkeypatch.setattr(ai_prov, "_call_qwen_vl_hf_api", mock_hf)
    monkeypatch.setattr(ai_prov, "_call_openrouter_api", mock_openrouter)
    monkeypatch.setattr(ai_prov, "call_gemini_generate_content", mock_gemini)

    res_txt, prov_txt, err_txt = ai_prov.generate_ai_content("Generate 2 MCQs")
    assert err_txt is None
    assert res_txt["candidates"][0]["content"]["parts"][0]["text"] == '{"ok": true}'
    assert prov_txt == "OpenRouter (google/gemini-2.0-flash-exp:free)"
    assert calls == [("hf", False), ("openrouter", False)]

    # Now fail OpenRouter too and confirm Gemini runs next
    calls.clear()
    monkeypatch.setattr(
        ai_prov,
        "_call_openrouter_api",
        lambda *a, **kw: (calls.append(("openrouter", bool(kw.get("image_b64")))) or (None, None, "OR HTTP 429")),
    )
    res_vis, prov_vis, err_vis = ai_prov.generate_ai_content("Extract image Qs", image_b64="YWJj", image_mime="image/png")
    assert err_vis is None
    assert prov_vis == "Gemini AI"
    assert calls == [("hf", True), ("openrouter", True), ("gemini", True)]


def test_openrouter_vision_request_payload_and_multipart_response(monkeypatch):
    """_call_openrouter_api formats multimodal image_url payload and retries next vision model on 404."""
    seen_payloads = []

    class _FakeResp:
        def __init__(self, data):
            self._raw = json.dumps(data).encode("utf-8")

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def mock_urlopen(req, timeout=90):
        body = json.loads(req.data.decode("utf-8"))
        seen_payloads.append(body)
        if body["model"] == "bad/vision-model":
            import io
            import urllib.error
            raise urllib.error.HTTPError(
                req.full_url, 404, "Not Found", {}, io.BytesIO(b'{"error":{"message":"model not found"}}')
            )
        return _FakeResp({
            "choices": [{
                "message": {
                    "content": [{"type": "text", "text": '[{"question": "Ray optics"}]'}]
                }
            }]
        })

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    text, model, err = ai_prov._call_openrouter_api(
        "Extract diagram question",
        "sk-or-abc",
        image_b64="AQID",
        image_mime="image/png",
        vision_model="bad/vision-model",
    )
    assert err is None
    assert text == '[{"question": "Ray optics"}]'
    assert model == "qwen/qwen2.5-vl-72b-instruct:free"
    assert len(seen_payloads) == 2

    # First call tried explicit vision_model override; second tried default vision model
    msg_content = seen_payloads[1]["messages"][1]["content"]
    assert isinstance(msg_content, list)
    assert msg_content[0] == {"type": "text", "text": "Extract diagram question"}
    assert msg_content[1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,AQID"}}


def test_call_vision_ai_bytes_uses_openrouter_vision_fallback(monkeypatch):
    """call_vision_ai accepts raw PNG bytes and falls back cleanly from HF to OpenRouter Vision."""
    fake_keys = {
        "hf_token": "hf_k",
        "huggingface": "hf_k",
        "openrouter": "or_k",
        "openrouter_model": "",
        "openrouter_vision_model": "qwen/qwen2.5-vl-72b-instruct:free",
        "gemini": "",
        "deepseek": "ds_k",
        "openai": "oa_k",
        "claude": "cl_k",
        "hf_model": "",
    }
    monkeypatch.setattr(ai_prov, "_get_ai_keys", lambda: fake_keys)
    monkeypatch.setattr(ai_prov, "_call_qwen_vl_hf_api", lambda *a, **kw: (None, "HF down"))
    monkeypatch.setattr(
        ai_prov,
        "_call_openrouter_api",
        lambda prompt, key, image_b64=None, **kw: (f"VISION_OK:{len(image_b64)}", "qwen/qwen2.5-vl-72b-instruct:free", None),
    )

    text, prov, err = ai_prov.call_vision_ai(b"\x89PNG\r\n\x1a\n", "Read this page")
    assert err is None
    assert text.startswith("VISION_OK:")
    assert prov == "OpenRouter (qwen/qwen2.5-vl-72b-instruct:free)"
