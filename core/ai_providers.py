"""Auto-modularized from app.py -> core/ai_providers.py"""

import hashlib
import json
import os
import queue
import re
import redis
import threading
import time
import time as _time
from rq import Queue as RQ_Queue
from core.database import get_db
from core.extensions import BASE_DIR, app
from core.utils import _normalize_correct_answer, is_language_subject, safe_json_loads, save_paper_to_repository


def get_working_model(api_key):
    """
    Try to find a working Gemini model by listing available models.
    Returns a model name string or default 'gemini-3.5-flash-lite'.
    """
    import urllib.request, json
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            models = data.get('models', [])
            supported_models = []
            for model in models:
                name = model.get('name', '').replace('models/', '')
                supported = model.get('supportedGenerationMethods', [])
                if 'generateContent' in supported:
                    supported_models.append(name)
            # Preference priority for valid active models
            for preferred in ['gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-flash-latest', 'gemini-2.5-pro', 'gemini-flash-lite-latest']:
                if preferred in supported_models:
                    return preferred
            for name in supported_models:
                if 'flash' in name or 'pro' in name:
                    return name
            if supported_models:
                return supported_models[0]
    except Exception:
        pass
    return 'gemini-3.5-flash-lite'



def call_gemini_generate_content(prompt, api_key, generation_config=None, timeout=60, image_b64=None, image_mime=None):
    """
    Robust Gemini API caller with automatic candidate model fallbacks, vision support, and HTTP 429 backoff/retry.
    Returns tuple: (result_dict, error_message)
    """
    import urllib.request, urllib.error, json, time
    if not generation_config:
        generation_config = {"temperature": 0.7, "maxOutputTokens": 8192}
    else:
        generation_config = dict(generation_config)
    # Force JSON output mode if prompt requests JSON structure
    if ("JSON" in prompt or "json" in prompt) and "response_mime_type" not in generation_config:
        generation_config["response_mime_type"] = "application/json"
    candidate_models = ['gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-flash-latest', 'gemini-2.5-pro', 'gemini-flash-lite-latest']
    detected = get_working_model(api_key)
    if detected and detected not in candidate_models:
        candidate_models.insert(0, detected)
    parts = [{"text": prompt}]
    if image_b64:
        clean_b64 = image_b64.strip()
        if clean_b64.startswith("data:"):
            if ";base64," in clean_b64:
                clean_b64 = clean_b64.split(";base64,", 1)[1]
        parts.append({
            "inline_data": {
                "mime_type": image_mime or "image/jpeg",
                "data": clean_b64
            }
        })
    payload_bytes = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": generation_config
    }).encode('utf-8')
    last_error = ""
    for model_name in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    url,
                    data=payload_bytes,
                    headers={'Content-Type': 'application/json'},
                    method='POST'
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    resp_data = resp.read().decode('utf-8')
                    if resp_data.lstrip().startswith('<'):
                        last_error = "Gemini API returned HTML instead of JSON."
                        break
                    return json.loads(resp_data), None
            except urllib.error.HTTPError as e:
                err_body = e.read().decode('utf-8')
                last_error = f"{model_name} HTTP {e.code}: {err_body}"
                if e.code in (404, 400):
                    break
                elif e.code == 429:
                    time.sleep(4)
                    continue
                else:
                    break
            except Exception as e:
                last_error = str(e)
                break
    if "429" in last_error or "quota" in last_error.lower() or "resource_exhausted" in last_error.lower():
        clean_msg = "Gemini API rate limit / free tier quota exceeded (HTTP 429). Please wait 30–60 seconds and try again, or check your API key quota at https://ai.google.dev."
    else:
        clean_msg = f"Gemini API error: {last_error[:300]}"
    return None, clean_msg



def _get_ai_keys():
    """
    Parse .env, apikey.env, .api_key, and OS environment for API keys across providers:
    Hugging Face (HF_TOKEN for Qwen2.5-VL), OpenRouter, Gemini, DeepSeek, OpenAI (ChatGPT), and Claude (Anthropic).
    """
    keys = {
        'hf_token': os.environ.get('HF_TOKEN', '') or os.environ.get('HUGGINGFACE_API_KEY', '') or os.environ.get('HF_API_KEY', ''),
        'openrouter': os.environ.get('OPENROUTER_API_KEY', ''),
        'openrouter_model': os.environ.get('OPENROUTER_MODEL', ''),
        'openrouter_vision_model': os.environ.get('OPENROUTER_VISION_MODEL', ''),
        'gemini': os.environ.get('GEMINI_API_KEY', '').strip().strip('"\''),
        'deepseek': os.environ.get('DEEPSEEK_API_KEY', '').strip().strip('"\''),
        'openai': os.environ.get('OPENAI_API_KEY', '').strip().strip('"\''),
        'claude': os.environ.get('CLAUDE_API_KEY', '') or os.environ.get('ANTHROPIC_API_KEY', ''),
        'huggingface': os.environ.get('HF_TOKEN', '') or os.environ.get('HUGGINGFACE_API_KEY', '') or os.environ.get('HF_API_KEY', ''),
        'hf_model': os.environ.get('HF_MODEL', '') or os.environ.get('HUGGINGFACE_MODEL', '')
    }
    for k in keys:
        keys[k] = keys[k].strip().strip('"\'')
    # 1. Primary Master Sources: .env and apikey.env files in project root (BASE_DIR)
    for env_name in ['.env', 'apikey.env']:
        env_path = os.path.join(BASE_DIR, env_name)
        if os.path.exists(env_path):
            try:
                with open(env_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        line_s = line.strip()
                        if not line_s or line_s.startswith('#') or '=' not in line_s:
                            continue
                        parts = line_s.split('=', 1)
                        k_name = parts[0].strip().upper()
                        val = parts[1].strip().strip('"\'')
                        if not val:
                            continue
                        if k_name == 'HF_TOKEN':
                            keys['hf_token'] = val
                            keys['huggingface'] = val
                        elif k_name == 'OPENROUTER_VISION_MODEL':
                            keys['openrouter_vision_model'] = val
                        elif k_name == 'OPENROUTER_MODEL':
                            keys['openrouter_model'] = val
                        elif 'OPENROUTER' in k_name and 'KEY' in k_name:
                            keys['openrouter'] = val
                        elif k_name == 'OPENROUTER_API_KEY':
                            keys['openrouter'] = val
                        elif 'GEMINI' in k_name:
                            keys['gemini'] = val
                        elif 'DEEPSEEK' in k_name:
                            keys['deepseek'] = val
                        elif ('OPENAI' in k_name or 'CHATGPT' in k_name):
                            keys['openai'] = val
                        elif ('CLAUDE' in k_name or 'ANTHROPIC' in k_name):
                            keys['claude'] = val
                        elif ('HUGGINGFACE_MODEL' in k_name or 'HF_MODEL' in k_name):
                            keys['hf_model'] = val
                        elif ('HUGGINGFACE' in k_name or 'HF_' in k_name):
                            keys['huggingface'] = val
                            if not keys.get('hf_token'):
                                keys['hf_token'] = val
            except Exception:
                pass
    # 2. Secondary Fallback / Sync: .api_key file (used by batch tools)
    dot_key_path = os.path.join(BASE_DIR, '.api_key')
    if os.path.exists(dot_key_path):
        try:
            val = open(dot_key_path, 'r', encoding='utf-8').read().strip().strip('"\'')
            if val and not val.startswith('#') and not keys['gemini']:
                keys['gemini'] = val
        except Exception:
            pass
    # Keep .api_key in sync with current active Gemini key
    if keys['gemini']:
        try:
            with open(dot_key_path, 'w', encoding='utf-8') as f:
                f.write(keys['gemini'])
        except Exception:
            pass
    return keys



def _call_qwen_vl_hf_api(prompt, api_key, image_b64=None, image_mime='image/jpeg', timeout=90):
    """
    Call Qwen/Qwen2.5-VL-7B-Instruct on Hugging Face Router (https://router.huggingface.co/v1).
    Supports multimodal inputs: Text prompt + optional Base64 Image/Diagram.
    Features robust error handling for HTTP 429 (Rate Limit), 503 (Model Loading / Service Unavailable),
    403/401 auth errors, and timeouts to allow smooth failover.
    """
    import urllib.request, urllib.error, json, time
    if not api_key:
        return None, "No Hugging Face token provided."
    url = "https://router.huggingface.co/v1/chat/completions"
    model_name = "Qwen/Qwen2.5-VL-7B-Instruct"
    # Multimodal user message formatting: Text + optional Image
    if image_b64:
        clean_b64 = image_b64.strip()
        data_url = clean_b64 if clean_b64.startswith("data:") else f"data:{image_mime or 'image/jpeg'};base64,{clean_b64}"
        user_content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}}
        ]
    else:
        user_content = prompt
    payload_data = {
        "model": model_name,
        "messages": [
            {
                "role": "system",
                "content": "You are a professional educational question paper generator. Always return clean, valid JSON output without markdown fences."
            },
            {
                "role": "user",
                "content": user_content
            }
        ],
        "temperature": 0.7,
        "max_tokens": 4096
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key.strip()}",
        "User-Agent": "RRB-CBT-Qwen-VL-Engine/1.0"
    }
    last_err = ""
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload_data).encode('utf-8'),
                headers=headers,
                method='POST'
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp_bytes = resp.read()
                res = json.loads(resp_bytes.decode('utf-8'))
                if 'choices' in res and res['choices'] and 'message' in res['choices'][0]:
                    content = res['choices'][0]['message'].get('content', '')
                    if content and content.strip():
                        return content.strip(), None
                    return None, "Qwen-VL returned empty content."
                return None, "Qwen-VL: Unexpected response structure from HF router."
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', errors='replace')
            try:
                err_json = json.loads(err_body)
                err_detail = err_json.get('error', err_body)
                if isinstance(err_detail, dict):
                    err_detail = err_detail.get('message', str(err_detail))
            except Exception:
                err_detail = err_body
            last_err = f"HF HTTP {e.code}: {str(err_detail)[:250]}"
            app.logger.warning(f"[Qwen-VL Engine] Attempt {attempt+1} failed with {last_err}")
            if e.code == 429:
                return None, f"Hugging Face Rate Limit (HTTP 429): {err_detail}"
            elif e.code == 503:
                if attempt == 0:
                    time.sleep(3)
                    continue
                return None, f"Hugging Face Service Unavailable / Model Loading (HTTP 503): {err_detail}"
            elif e.code in (401, 403):
                return None, f"Hugging Face Auth/Permission Error (HTTP {e.code}): {err_detail}"
            else:
                break
        except urllib.error.URLError as e:
            last_err = f"HF Network Error: {str(e)}"
            break
        except Exception as e:
            last_err = f"HF Qwen-VL Error: {str(e)}"
            break
    return None, last_err



def _call_deepseek_api(prompt, api_key, timeout=90):
    """Call DeepSeek AI chat completions API (OpenAI-compatible)"""
    import urllib.request, urllib.error, json
    url = "https://api.deepseek.com/chat/completions"
    payload = json.dumps({
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": 4096
    }).encode('utf-8')
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method='POST'
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode('utf-8'))
            text = res['choices'][0]['message']['content'].strip()
            return text, None
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8')
        try:
            msg = json.loads(err_body).get('error', {}).get('message', err_body)
        except Exception:
            msg = err_body
        return None, f"DeepSeek HTTP {e.code}: {msg[:300]}"
    except Exception as e:
        return None, f"DeepSeek Error: {str(e)}"



def _call_openai_api(prompt, api_key, timeout=90):
    """Call OpenAI ChatGPT API (gpt-4o-mini / gpt-3.5-turbo)"""
    import urllib.request, urllib.error, json
    models = ["gpt-4o-mini", "gpt-3.5-turbo"]
    last_err = ""
    for model_name in models:
        url = "https://api.openai.com/v1/chat/completions"
        payload = json.dumps({
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            "max_tokens": 4096
        }).encode('utf-8')
        req = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method='POST'
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode('utf-8'))
                text = res['choices'][0]['message']['content'].strip()
                return text, None
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8')
            try:
                msg = json.loads(err_body).get('error', {}).get('message', err_body)
            except Exception:
                msg = err_body
            last_err = f"OpenAI HTTP {e.code}: {msg[:300]}"
            if e.code in (404, 400) and 'model' in last_err.lower():
                continue
            else:
                break
        except Exception as e:
            last_err = f"OpenAI Error: {str(e)}"
            break
    return None, last_err



def _call_claude_api(prompt, api_key, timeout=90):
    """Call Anthropic Claude API (claude-3-5-haiku-20241022 / claude-3-haiku-20240307)"""
    import urllib.request, urllib.error, json
    models = ["claude-3-5-haiku-20241022", "claude-3-haiku-20240307"]
    last_err = ""
    for model_name in models:
        url = "https://api.anthropic.com/v1/messages"
        payload = json.dumps({
            "model": model_name,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": prompt}]
        }).encode('utf-8')
        req = urllib.request.Request(
            url, data=payload,
            headers={
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01"
            },
            method='POST'
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode('utf-8'))
                text = res['content'][0]['text'].strip()
                return text, None
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8')
            try:
                err_json = json.loads(err_body)
                msg = err_json.get('error', {}).get('message', err_body)
            except Exception:
                msg = err_body
            last_err = f"Claude HTTP {e.code}: {msg[:300]}"
            if e.code in (404, 400) and 'model' in last_err.lower():
                continue
            else:
                break
        except Exception as e:
            last_err = f"Claude Error: {str(e)}"
            break
    return None, last_err



def _call_huggingface_api(prompt, api_key, timeout=90):
    """Call Hugging Face Inference API (Serverless Open-Source fallback models)"""
    import urllib.request, urllib.error, json
    keys = _get_ai_keys()
    custom_model = keys.get('hf_model')
    models = [
        "Qwen/Qwen2.5-7B-Instruct",
        "meta-llama/Llama-3.1-8B-Instruct",
        "mistralai/Mistral-7B-Instruct-v0.3",
        "Qwen/Qwen2.5-Coder-32B-Instruct"
    ]
    if custom_model and custom_model not in models:
        models.insert(0, custom_model)
    elif custom_model and custom_model in models:
        models.remove(custom_model)
        models.insert(0, custom_model)
    last_err = ""
    for model_name in models:
        url = "https://router.huggingface.co/v1/chat/completions"
        payload = json.dumps({
            "model": model_name,
            "messages": [
                {"role": "system", "content": "You are a professional educational question paper generator. Always return clean JSON array output."},
                {"role": "user", "content": prompt}
            ],
            "max_tokens": 4096,
            "temperature": 0.7
        }).encode('utf-8')
        req = urllib.request.Request(
            url, data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RRB-CBT-Engine"
            },
            method='POST'
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode('utf-8'))
                text = res['choices'][0]['message']['content'].strip()
                return text, None
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8')
            try:
                err_json = json.loads(err_body)
                msg = err_json.get('error', {}).get('message', err_body)
                if isinstance(err_json.get('error'), str):
                    msg = err_json.get('error')
            except Exception:
                msg = err_body
            last_err = f"Hugging Face HTTP {e.code}: {msg[:300]}"
            if e.code in (404, 400, 503):
                continue
            else:
                break
        except Exception as e:
            last_err = f"Hugging Face Error: {str(e)}"
            break
    return None, last_err



def _extract_openai_message_text(res_json) -> str:
    """Normalize string or multipart list `content` returned by OpenAI/OpenRouter responses."""
    choices = res_json.get('choices') or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    msg = choices[0].get('message') or {}
    content = msg.get('content', '')
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get('text'):
                parts.append(str(item['text']))
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts).strip()
    return str(content or '').strip()


def _call_openrouter_api(prompt, api_key, image_b64=None, image_mime='image/jpeg', timeout=90, vision_model='', text_model=''):
    """
    Call OpenRouter API (https://openrouter.ai/api/v1/chat/completions).
    When `image_b64` is provided, routes strictly across vision-capable models; otherwise
    uses text/reasoning models. Returns (content_text, used_model_or_None, error_message).
    """
    import urllib.request, urllib.error, json

    if not api_key:
        return None, None, "No OpenRouter API key provided."

    url = "https://openrouter.ai/api/v1/chat/completions"
    is_vision = bool(image_b64)

    if is_vision:
        clean_b64 = image_b64.strip()
        data_url = clean_b64 if clean_b64.startswith("data:") else f"data:{image_mime or 'image/jpeg'};base64,{clean_b64}"
        user_content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}}
        ]
        candidate_models = [
            "qwen/qwen2.5-vl-72b-instruct:free",
            "google/gemini-2.0-flash-exp:free",
            "meta-llama/llama-3.2-11b-vision-instruct:free",
            "qwen/qwen2.5-vl-32b-instruct:free",
            "openai/gpt-4o-mini",
            "google/gemini-2.5-flash",
        ]
        if text_model and any(tok in text_model.lower() for tok in ('vl', 'vision', 'gemini', 'gpt-4o', 'claude-3')):
            if text_model in candidate_models:
                candidate_models.remove(text_model)
            candidate_models.insert(0, text_model)
        if vision_model:
            if vision_model in candidate_models:
                candidate_models.remove(vision_model)
            candidate_models.insert(0, vision_model)
    else:
        user_content = prompt
        candidate_models = [
            "google/gemini-2.0-flash-exp:free",
            "meta-llama/llama-3.3-70b-instruct:free",
            "qwen/qwen-2.5-72b-instruct:free",
            "deepseek/deepseek-chat-v3-0324:free",
            "openai/gpt-4o-mini",
        ]
        if text_model:
            if text_model in candidate_models:
                candidate_models.remove(text_model)
            candidate_models.insert(0, text_model)

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key.strip()}",
        "HTTP-Referer": "http://localhost:5000",
        "X-Title": "RRB CBT Platform",
        "User-Agent": "RRB-CBT-OpenRouter/1.0",
    }

    last_err = ""
    for model_name in candidate_models:
        payload_data = {
            "model": model_name,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a professional educational question paper assistant. Follow formatting and JSON instructions strictly."
                },
                {
                    "role": "user",
                    "content": user_content
                }
            ],
            "temperature": 0.7 if not is_vision else 0.2,
            "max_tokens": 4096,
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload_data).encode('utf-8'),
                headers=headers,
                method='POST'
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode('utf-8'))
                content = _extract_openai_message_text(res)
                if content:
                    return content, model_name, None
                last_err = f"{model_name}: OpenRouter returned empty content."
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', errors='replace')
            try:
                err_json = json.loads(err_body)
                msg = err_json.get('error', err_body)
                if isinstance(msg, dict):
                    msg = msg.get('message', str(msg))
            except Exception:
                msg = err_body
            last_err = f"{model_name} HTTP {e.code}: {str(msg)[:250]}"
            app.logger.warning(f"[OpenRouter] {last_err}")
            if e.code in (401, 403):
                return None, None, f"OpenRouter Auth Error (HTTP {e.code}): {str(msg)[:200]}"
            # Retry next model candidate on 400/402/404/429/5xx
            continue
        except Exception as e:
            last_err = f"{model_name} Error: {str(e)}"
            app.logger.warning(f"[OpenRouter] {last_err}")
            continue

    return None, None, last_err or "OpenRouter request failed."


def generate_ai_content(prompt, timeout=90, image_b64=None, image_mime=None):
    """
    Multi-provider AI generator with Qwen2.5-VL-7B-Instruct as Main Engine and OpenRouter right after Hugging Face:
    - Priority 1 (MAIN ENGINE): Qwen/Qwen2.5-VL-7B-Instruct via Hugging Face Router (supports Vision + Text)
    - Priority 2 (FALLBACK 1): OpenRouter API (supports Vision models when image_b64 provided + Text models)
    - Priority 3 (FALLBACK 2): Google Gemini (supports Vision + Text)
    - Priority 4 (FALLBACK 3): DeepSeek AI
    - Priority 5 (FALLBACK 4): OpenAI ChatGPT
    - Priority 6 (FALLBACK 5): Anthropic Claude
    - Priority 7 (FALLBACK 6): General Hugging Face Text Models
    Returns (result_dict, provider_name, error_message).
    """
    keys = _get_ai_keys()
    errors = []
    hf_token = keys.get('hf_token') or keys.get('huggingface')
    openrouter_key = keys.get('openrouter')

    # ── Priority 1 (MAIN ENGINE): Qwen/Qwen2.5-VL-7B-Instruct via Hugging Face Router ──
    if hf_token:
        text, err = _call_qwen_vl_hf_api(prompt, hf_token, image_b64=image_b64, image_mime=image_mime, timeout=timeout)
        if text:
            res_dict = {'candidates': [{'content': {'parts': [{'text': text}]}}]}
            return res_dict, 'Qwen 2.5-VL (Hugging Face)', None
        app.logger.warning(f"Qwen2.5-VL-7B-Instruct failed, falling back to OpenRouter/secondary engines: {err}")
        errors.append(f"Qwen-VL: {err}")

    # ── Priority 2 (FALLBACK 1): OpenRouter (Vision + Text) ─────────────────────────────
    if openrouter_key:
        text, used_model, err = _call_openrouter_api(
            prompt,
            openrouter_key,
            image_b64=image_b64,
            image_mime=image_mime,
            timeout=timeout,
            vision_model=keys.get('openrouter_vision_model', ''),
            text_model=keys.get('openrouter_model', ''),
        )
        if text:
            res_dict = {'candidates': [{'content': {'parts': [{'text': text}]}}]}
            label = f"OpenRouter ({used_model})" if used_model else "OpenRouter"
            return res_dict, label, None
        app.logger.warning(f"OpenRouter failed, trying alternate providers: {err}")
        errors.append(f"OpenRouter: {err}")

    # ── Priority 3 (FALLBACK 2): Google Gemini ──────────────────────────────────────────
    if keys.get('gemini'):
        res_dict, err = call_gemini_generate_content(prompt, keys['gemini'], timeout=timeout, image_b64=image_b64, image_mime=image_mime)
        if res_dict:
            return res_dict, 'Gemini AI', None
        app.logger.warning(f"Gemini AI failed, trying alternate providers: {err}")
        errors.append(f"Gemini: {err}")

    # ── Priority 4 (FALLBACK 3): DeepSeek AI ────────────────────────────────────────────
    if keys.get('deepseek') and not image_b64:
        text, err = _call_deepseek_api(prompt, keys['deepseek'], timeout=timeout)
        if text:
            res_dict = {'candidates': [{'content': {'parts': [{'text': text}]}}]}
            return res_dict, 'DeepSeek AI', None
        app.logger.warning(f"DeepSeek AI failed: {err}")
        errors.append(f"DeepSeek: {err}")

    # ── Priority 5 (FALLBACK 4): OpenAI ChatGPT ─────────────────────────────────────────
    if keys.get('openai') and not image_b64:
        text, err = _call_openai_api(prompt, keys['openai'], timeout=timeout)
        if text:
            res_dict = {'candidates': [{'content': {'parts': [{'text': text}]}}]}
            return res_dict, 'ChatGPT (OpenAI)', None
        app.logger.warning(f"OpenAI ChatGPT failed: {err}")
        errors.append(f"OpenAI: {err}")

    # ── Priority 6 (FALLBACK 5): Anthropic Claude ───────────────────────────────────────
    if keys.get('claude') and not image_b64:
        text, err = _call_claude_api(prompt, keys['claude'], timeout=timeout)
        if text:
            res_dict = {'candidates': [{'content': {'parts': [{'text': text}]}}]}
            return res_dict, 'Claude AI', None
        app.logger.warning(f"Claude AI failed: {err}")
        errors.append(f"Claude: {err}")

    # ── Priority 7 (FALLBACK 6): General Hugging Face Text Models ───────────────────────
    if hf_token and not image_b64:
        text, err = _call_huggingface_api(prompt, hf_token, timeout=timeout)
        if text:
            res_dict = {'candidates': [{'content': {'parts': [{'text': text}]}}]}
            return res_dict, 'Hugging Face AI (Text)', None
        app.logger.warning(f"Hugging Face Text failed: {err}")
        errors.append(f"Hugging Face Text: {err}")
    if not any(v for k, v in keys.items() if k not in ('openrouter_model', 'openrouter_vision_model', 'hf_model')):
        return None, None, "No AI API key found. Please set HF_TOKEN, OPENROUTER_API_KEY, GEMINI_API_KEY, DEEPSEEK_API_KEY, OPENAI_API_KEY, or CLAUDE_API_KEY in .env or apikey.env."
    combined_err = " | ".join(errors) if errors else "All configured AI engines failed."
    return None, None, f"AI Generation Failed: {combined_err}"


def has_vision_provider_configured() -> bool:
    """Return True if Hugging Face (Qwen2.5-VL), OpenRouter (Vision), or Gemini key is set."""
    keys = _get_ai_keys()
    return bool(keys.get('hf_token') or keys.get('huggingface') or keys.get('openrouter') or keys.get('gemini'))


def has_any_ai_provider_configured() -> bool:
    """Return True if any AI provider API key is configured."""
    keys = _get_ai_keys()
    return any(
        bool(v)
        for k, v in keys.items()
        if k not in ('openrouter_model', 'openrouter_vision_model', 'hf_model')
    )


def call_vision_ai(image_input, prompt, timeout=90, image_mime='image/png'):
    """
    Shared multimodal Vision helper for PDF page OCR/question extraction and image prompts.
    Follows priority order: Hugging Face Qwen2.5-VL -> OpenRouter Vision -> Gemini Vision.
    Returns (raw_text, provider_name, error_message).
    """
    import base64 as _b64

    if isinstance(image_input, (bytes, bytearray)):
        img_b64 = _b64.b64encode(bytes(image_input)).decode('utf-8')
    else:
        img_b64 = str(image_input or '').strip()
    if not img_b64:
        return None, None, "Empty image payload."

    res_dict, provider, err = generate_ai_content(prompt, timeout=timeout, image_b64=img_b64, image_mime=image_mime)
    if res_dict:
        try:
            text = res_dict['candidates'][0]['content']['parts'][0]['text'].strip()
            if text:
                return text, provider, None
        except Exception:
            pass
    return None, None, err or "No vision model returned usable output."



def _get_gemini_key():
    env_path = os.path.join(BASE_DIR, 'apikey.env')
    if os.path.exists(env_path):
        try:
            content = open(env_path, 'r', encoding='utf-8').read().strip()
            if content:
                if 'GEMINI_API_KEY=' in content:
                    key = content.split('GEMINI_API_KEY=', 1)[1].split('\n', 1)[0].strip().strip('"\'')
                    if key:
                        os.environ['GEMINI_API_KEY'] = key
                        return key
        except Exception:
            pass
    return os.environ.get('GEMINI_API_KEY', '').strip().strip('"\'')



def _build_ai_prompt(class_, section, subject, chapter, test_no, remark, type_instructions, board='CBSE'):
    board_str = (board or 'CBSE').strip()
    subj_lower = (subject or '').strip().lower()
    is_hindi = any(h in subj_lower for h in ['hindi', 'हिन्दी', 'हिंदी'])
    is_english = any(e in subj_lower for e in ['english', 'अंग्रेजी', 'अंग्रेज़ी'])
    if is_hindi:
        persona = f"You are an expert {board_str} Hindi Subject Teacher and question paper generator."
        lang_rule = """- STRICT HINDI LANGUAGE RULE (MANDATORY):
  * The subject is HINDI. Therefore, you MUST generate ALL questions, options, and explanations in pure HINDI language ONLY (Devanagari script, e.g. "निम्नलिखित में से कौन सा शब्द...", "(क) ...", "(ख) ...").
  * 'question' MUST be in Hindi. 'question_hi' must also contain the same Hindi question.
  * 'option_a', 'option_b', 'option_c', 'option_d' MUST be in Hindi only.
  * 'option_a_hi', 'option_b_hi', 'option_c_hi', 'option_d_hi' must contain the corresponding Hindi options.
  * DO NOT write questions or options in English under any circumstance."""
    elif is_english:
        persona = f"You are an expert {board_str} English Subject Teacher and question paper generator."
        lang_rule = """- STRICT ENGLISH LANGUAGE RULE (MANDATORY):
  * The subject is ENGLISH. Generate ALL questions and options strictly in ENGLISH language.
  * DO NOT convert, translate, or output questions/options in Hindi.
  * Set 'question_hi', 'option_a_hi', 'option_b_hi', 'option_c_hi', 'option_d_hi' to empty strings ""."""
    elif is_language_subject(subject):
        persona = f"You are an expert {board_str} {subject} Subject Teacher and question paper generator."
        lang_rule = f"""- STRICT {subject.upper()} LANGUAGE RULE (MANDATORY):
  * The subject is {subject} (a Language Subject). Generate ALL questions, options, and explanations strictly in {subject} language only.
  * DO NOT convert, translate, or output questions/options in any other language.
  * Set 'question_hi', 'option_a_hi', 'option_b_hi', 'option_c_hi', 'option_d_hi' to empty strings ""."""
    else:
        persona = f"You are an expert {board_str} {subject} question paper generator following the official {board_str} syllabus."
        lang_rule = f"""- STRICT LANGUAGE RULE (MANDATORY):
  * Since the subject is {subject} (NOT Hindi), generate all primary questions and options ('question', 'option_a', 'option_b', 'option_c', 'option_d') strictly in ENGLISH.
  * DO NOT convert or translate the primary question/options into Hindi.
  * You may provide standard secondary translations strictly in the '_hi' fields ('question_hi', 'option_a_hi', 'option_b_hi', 'option_c_hi', 'option_d_hi') for student reference, but the primary question and option fields MUST remain in English."""
    try:
        from diagrams import diagram_catalog_text
        diagram_catalog_block = diagram_catalog_text(subject) or "(none available for this subject)"
    except Exception:
        diagram_catalog_block = "(unavailable)"
    return f"""{persona}

Board: {board_str} | Class: {class_}{section} | Subject: {subject} | Chapter/Topics: {chapter} | Test No: {test_no}

Teacher instructions: {remark if remark else 'Standard difficulty, balanced coverage'}

Generate EXACTLY these question types:

{chr(10).join(type_instructions)}

OUTPUT: Return ONLY a valid JSON array. No markdown. No text before or after.

Every object must have ALL keys:

question_type, content_type, question, question_hi, option_a, option_a_hi, option_b, option_b_hi, option_c, option_c_hi, option_d, option_d_hi, correct_answer, alternates, smiles, circuit_type, image_prompt, image_keywords, marks, explanation

RULES:

{lang_rule}

- EXPLANATION / SOLUTION RULE (MANDATORY):
  * For every question, provide a concise, clear 1-2 sentence educational explanation in the 'explanation' key explaining why the correct answer is right.

- MATH LaTeX RULES: Inline $...$, Block $$...$$

- Escape backslashes in JSON: \\\\frac not \\frac

- CHEMISTRY mhchem RULES: For chemical equations use \\ce{{}} inside $...$ (escape braces in JSON as {{}})

  e.g. "$\\\\ce{{H2SO4 + 2NaOH -> Na2SO4 + 2H2O}}$"

  e.g. "$\\\\ce{{CaCO3(s) -> CaO(s) + CO2(g)}}$" for state symbols

  e.g. "$\\\\ce{{N2 + 3H2 <=> 2NH3}}$" for equilibrium arrows

  e.g. "$\\\\ce{{Fe^{{2+}} + 2e- -> Fe}}$" for ionic equations

  For simple formulas use $\\\\ce{{H2O}}$, $\\\\ce{{H2SO4}}$, $\\\\ce{{Ca(OH)2}}$

  Set content_type="chemistry" for all chemistry questions.

- DIAGRAM / CIRCUIT / MOLECULE / OFFLINE 2D SPEC RULES:

  * Include a "diagram" object ONLY if the question genuinely needs a visual 2D diagram, and ONLY using types & parameters from this offline catalog (leave out or set "diagram": null otherwise):
{diagram_catalog_block}

  * Legacy hints: for electrical circuit questions (resistors, battery, switches, logic gates), provide 'circuit_type' and 'image_prompt'; for organic molecules provide 'smiles'; for science diagrams provide 'image_prompt' and 'image_keywords'.

- QUESTION TYPE RULES (MANDATORY):
  * For MCQ: 'question_type'="MCQ". Provide distinct choices in option_a, option_b, option_c, option_d. 'correct_answer' MUST be the correct option letter ('A', 'B', 'C', or 'D') or full correct option text. Set alternates=[].
  * For Assertion-Reason: 'question_type'="Assertion-Reason". Provide standard CBSE options in option_a/b/c/d. 'correct_answer' MUST be 'A', 'B', 'C', or 'D'. Set alternates=[].
  * For True/False: 'question_type'="true_false". Set option_a="True", option_b="False", option_c="", option_d="". 'correct_answer' MUST be strictly "True" or "False" (NEVER "N/A"). Set alternates=[].
  * For One-Word (Typed): 'question_type'="one_word". Set option_a="", option_b="", option_c="", option_d="". 'correct_answer' MUST be the exact primary scientific term or keyword (e.g. "oxygen"). Provide 'alternates' as an array of accepted scientific synonyms, chemical symbols, common abbreviations, or alternative spellings (e.g. ["O2", "dioxygen", "oxygen gas"]) (NEVER "N/A").
  * For Fill in the Blank: 'question_type'="fill_blank". The question text MUST include numbered blank placeholder {{1}} (and {{2}} if multiple blanks). Set option_a="", option_b="", option_c="", option_d="". 'correct_answer' MUST be the exact answer for the blank (e.g. "variable"), or if multiple blanks separate with " | " (e.g. "main | System.out.println") (NEVER "N/A"). Provide 'alternates' as an array of accepted synonyms, abbreviations, or symbols for the blank(s).

- Leave smiles="", circuit_type="", image_prompt="", image_keywords=[] when no diagram is needed.

Return ONLY the JSON array starting with [ and ending with ]."""



def generate_cbt_questions_in_batches(class_, section, subject, chapter, test_no, remark, type_counts, board='CBSE', max_batch_size=10):
    """
    Generates CBT questions in structured batches to avoid LLM token limits (e.g. Gemini 8192 / DeepSeek 4096).
    Guarantees full question counts (e.g. 50 MCQs) without response truncation.
    """
    total_requested = sum(cnt for _, cnt in type_counts if cnt > 0)
    if total_requested == 0:
        return [], "No questions requested"
    # If small request (<= 12), single batch is sufficient and fastest
    if total_requested <= 12:
        batches = [[(label, cnt) for label, cnt in type_counts if cnt > 0]]
    else:
        batches = []
        for label, cnt in type_counts:
            if cnt <= 0:
                continue
            rem = cnt
            while rem > 0:
                chunk = min(rem, max_batch_size)
                batches.append([(label, chunk)])
                rem -= chunk
    all_questions = []
    seen_stems = []
    total_batches = len(batches)
    last_batch_err = ""
    app.logger.info(f"Generating {total_requested} questions across {total_batches} AI batches (class={class_}{section}, subject={subject}, chapter={chapter})")
    for b_idx, batch_specs in enumerate(batches, start=1):
        type_instructions = []
        batch_q_count = 0
        batch_label = ""
        for label, cnt in batch_specs:
            batch_q_count += cnt
            batch_label = label
            if label.startswith(f"{cnt} "):
                type_instructions.append(label)
            else:
                type_instructions.append(f"{cnt} {label}")
        batch_context = f"Batch {b_idx} of {total_batches}."
        if total_batches > 1:
            batch_context += f" Generate exactly {batch_q_count} unique questions."
            if seen_stems:
                exclusions = "\n".join(f"- {s}" for s in seen_stems[-15:])
                batch_context += f" DO NOT repeat or duplicate any of these previously generated questions:\n{exclusions}"
            batch_context += " Ensure diverse, balanced syllabus coverage across all subtopics of the chapter."
        full_remark = f"{remark} | {batch_context}".strip(' |') if remark else batch_context
        ai_prompt = _build_ai_prompt(
            class_, section, subject, chapter, test_no,
            remark=full_remark,
            type_instructions=type_instructions,
            board=board
        )
        parsed_batch = None
        for attempt in range(3):
            try:
                result, provider, err_msg = generate_ai_content(ai_prompt, timeout=75)
                if not result:
                    last_batch_err = err_msg or "AI returned empty response"
                    time.sleep(2 * (attempt + 1))
                    continue
                raw_text = result['candidates'][0]['content']['parts'][0]['text'].strip()
                if raw_text.startswith('```'):
                    first_line_end = raw_text.find('\n')
                    if first_line_end != -1:
                        raw_text = raw_text[first_line_end+1:].strip()
                    else:
                        raw_text = raw_text.lstrip('`').strip()
                        if raw_text.startswith('json'):
                            raw_text = raw_text[4:].strip()
                if raw_text.endswith('```'):
                    raw_text = raw_text[:-3].strip()
                questions_sub = safe_json_loads(raw_text)
                if questions_sub and isinstance(questions_sub, list) and len(questions_sub) > 0:
                    parsed_batch = questions_sub
                    break
                else:
                    last_batch_err = "Failed to parse JSON array from AI response"
            except Exception as e:
                last_batch_err = str(e)
            time.sleep(2 * (attempt + 1))
        if parsed_batch:
            for q in parsed_batch:
                if not isinstance(q, dict):
                    continue
                if q.get('diagram'):
                    try:
                        from diagrams import validate_diagram_spec
                        q['diagram'] = validate_diagram_spec(q['diagram'])
                    except Exception as diag_err:
                        app.logger.warning(f"Dropping invalid AI CBT diagram spec ({diag_err}): {q.get('diagram')!r}")
                        q.pop('diagram', None)
                # Normalize question_type and correct_answer across all question types
                raw_type = str(q.get('question_type') or batch_label).strip().lower().replace('-', '_').replace(' ', '_')
                raw_ans = str(q.get('correct_answer', '')).strip()
                if 'true' in raw_type or 'false' in raw_type or 'tf' == raw_type:
                    q['question_type'] = 'true_false'
                    c_norm = raw_ans.lower()
                    q['correct_answer'] = 'True' if c_norm in ('true', 't', '1', 'yes', 'सही', 'सत्य') else 'False'
                    q['option_a'] = 'True'
                    q['option_b'] = 'False'
                    q['option_c'] = ''
                    q['option_d'] = ''
                elif 'fill' in raw_type or 'blank' in raw_type:
                    q['question_type'] = 'fill_blank'
                    q['option_a'] = ''
                    q['option_b'] = ''
                    q['option_c'] = ''
                    q['option_d'] = ''
                    # Preserve raw answer text (e.g. word or "word1 | word2")
                    q['correct_answer'] = raw_ans if raw_ans and raw_ans.upper() != 'N/A' else 'Answer'
                elif 'one_word' in raw_type or 'word' in raw_type or 'short' in raw_type:
                    q['question_type'] = 'one_word'
                    q['option_a'] = ''
                    q['option_b'] = ''
                    q['option_c'] = ''
                    q['option_d'] = ''
                    # Preserve exact word
                    q['correct_answer'] = raw_ans if raw_ans and raw_ans.upper() != 'N/A' else 'Answer'
                elif 'assertion' in raw_type:
                    q['question_type'] = 'Assertion-Reason'
                    letter = _normalize_correct_answer(raw_ans, q.get('option_a', ''), q.get('option_b', ''), q.get('option_c', ''), q.get('option_d', ''))
                    if letter in ('A', 'B', 'C', 'D'):
                        q['correct_answer'] = f"option_{letter.lower()}"
                else:
                    q['question_type'] = 'MCQ'
                    letter = _normalize_correct_answer(raw_ans, q.get('option_a', ''), q.get('option_b', ''), q.get('option_c', ''), q.get('option_d', ''))
                    if letter in ('A', 'B', 'C', 'D'):
                        q['correct_answer'] = f"option_{letter.lower()}"
                q_stem = (q.get('question') or '').strip()
                if q_stem:
                    seen_stems.append(q_stem[:70])
                all_questions.append(q)
            app.logger.info(f"Batch {b_idx}/{total_batches} generated {len(parsed_batch)} questions (Total collected so far: {len(all_questions)})")
        else:
            app.logger.error(f"Batch {b_idx}/{total_batches} failed after 3 attempts: {last_batch_err}")
        # Sleep briefly between batches to respect rate limits
        if b_idx < total_batches:
            time.sleep(1.2)
    # Top-up deficit check if minor shortage occurred
    deficit = total_requested - len(all_questions)
    if 1 <= deficit <= 20 and all_questions:
        app.logger.info(f"Topping up {deficit} missing questions...")
        topup_instructions = [f"{deficit} MCQ (4 options)"]
        exclusions = "\n".join(f"- {s}" for s in seen_stems[-15:])
        topup_remark = f"{remark} | Top-up exactly {deficit} questions. DO NOT repeat:\n{exclusions}".strip(' |')
        topup_prompt = _build_ai_prompt(class_, section, subject, chapter, test_no, topup_remark, topup_instructions, board=board)
        for t_attempt in range(2):
            try:
                res, prov, err = generate_ai_content(topup_prompt, timeout=60)
                if res:
                    raw = res['candidates'][0]['content']['parts'][0]['text'].strip()
                    if raw.startswith('```'):
                        first_line_end = raw.find('\n')
                        if first_line_end != -1:
                            raw = raw[first_line_end+1:].strip()
                        else:
                            raw = raw.lstrip('`').strip()
                            if raw.startswith('json'):
                                raw = raw[4:].strip()
                    if raw.endswith('```'):
                        raw = raw[:-3].strip()
                    topup_qs = safe_json_loads(raw)
                    if topup_qs and isinstance(topup_qs, list):
                        for q in topup_qs:
                            if not isinstance(q, dict): continue
                            if not q.get('question_type'): q['question_type'] = 'MCQ'
                            letter = _normalize_correct_answer(q.get('correct_answer',''), q.get('option_a',''), q.get('option_b',''), q.get('option_c',''), q.get('option_d',''))
                            if letter in ('A', 'B', 'C', 'D'): q['correct_answer'] = f"option_{letter.lower()}"
                            all_questions.append(q)
                        if len(all_questions) >= total_requested:
                            break
            except Exception as e:
                app.logger.warning(f"Top-up call attempt {t_attempt+1} failed: {e}")
            time.sleep(2)
    if len(all_questions) > total_requested:
        all_questions = all_questions[:total_requested]
    if not all_questions:
        return None, f"AI Generation Failed: {last_batch_err or 'No questions produced by AI'}"
    return all_questions, None



paper_job_results = {}



paper_job_lock = threading.Lock()



ai_paper_thread_queue = queue.Queue()



REDIS_AVAILABLE = False



redis_conn = None



rq_paper_queue = None



def init_redis_queue():
    global REDIS_AVAILABLE, redis_conn, rq_paper_queue
    try:
        r_host = os.environ.get('REDIS_HOST', 'localhost')
        r_port = int(os.environ.get('REDIS_PORT', 6379))
        r_db = int(os.environ.get('REDIS_DB', 0))
        r_client = redis.Redis(host=r_host, port=r_port, db=r_db, socket_timeout=1.5)
        r_client.ping()
        redis_conn = r_client
        rq_paper_queue = RQ_Queue('paper_generation', connection=redis_conn)
        REDIS_AVAILABLE = True
        app.logger.info("[+] Redis connected! Using Redis + RQ for background paper processing.")
    except Exception as e:
        REDIS_AVAILABLE = False
        app.logger.info(f"[!] Redis unavailable ({e}). Reverting to built-in Thread Queue worker.")



def process_ai_paper_job(job_data):
    """
    Core AI Paper Generation Task executed by Redis RQ Worker or Thread Queue.
    Generates paper via Gemini/multi-provider, formats .doc repository file,
    and inserts alert into teacher_notifications table.
    """
    job_id = job_data.get('job_id')
    prompt = job_data.get('prompt')
    teacher_id = job_data.get('teacher_id')
    teacher_name = job_data.get('teacher_name') or 'Admin'
    class_ = job_data.get('class_')
    section = job_data.get('section', 'A')
    subject = job_data.get('subject')
    exam_type = job_data.get('exam_type', 'Exam')
    duration = job_data.get('duration', '3 Hours')
    max_marks = job_data.get('max_marks', '100')
    school_name = job_data.get('school_name', 'RRB Group of Schools')
    with paper_job_lock:
        paper_job_results[job_id] = {
            'status': 'processing',
            'progress': 40,
            'message': 'AI engine generating questions and solution layout...'
        }
    try:
        result, provider, err_msg = generate_ai_content(prompt, timeout=90)
        if not result:
            with paper_job_lock:
                paper_job_results[job_id] = {'status': 'error', 'message': err_msg or 'AI generation failed'}
            return
        raw = result['candidates'][0]['content']['parts'][0]['text'].strip()
        if '```' in raw:
            for part in raw.split('```'):
                part = part.strip()
                if part.startswith('json'): part = part[4:].strip()
                if part.startswith('{'): raw = part; break
        paper_data = safe_json_loads(raw)
        if not paper_data:
            with paper_job_lock:
                paper_job_results[job_id] = {'status': 'error', 'message': 'Failed to parse generated paper JSON format. Please try again.'}
            return
        # Clean metadata from questions
        if isinstance(paper_data, dict) and 'sections' in paper_data:
            for sec in paper_data.get('sections', []):
                for q in sec.get('questions', []):
                    if isinstance(q.get('question'), str):
                        q['question'] = re.sub(r'\{"?meta(data)?"?:?.*\}', '', q['question'], flags=re.IGNORECASE).strip()
        # Save to repository: paper/Class_<N>/Section_<X>/
        abs_path, doc_filename, rel_link, *rest = save_paper_to_repository(
            paper_data, class_, section, subject, exam_type, teacher_name,
            meta={'school_name': school_name, 'duration': duration, 'max_marks': max_marks}
        )
        doc_link = f"/api/shared_papers/download/{rel_link}"
        with paper_job_lock:
            paper_job_results[job_id] = {
                'status': 'success',
                'progress': 100,
                'paper': paper_data,
                'doc_link': doc_link,
                'filename': doc_filename,
                'provider': provider
            }
        # Log notification into teacher_notifications table
        if teacher_id:
            try:
                conn = get_db()
                c = conn.cursor()
                c.execute("""INSERT INTO teacher_notifications (teacher_id, title, message, link)
                             VALUES (?, ?, ?, ?)""",
                          (teacher_id, "Descriptive Paper Ready!",
                           f"Your {subject} ({exam_type}) paper for Class {class_} {section} has been generated.",
                           doc_link))
                conn.commit()
                conn.close()
            except Exception as ex:
                app.logger.error(f"Error logging notification: {ex}")
    except Exception as e:
        with paper_job_lock:
            paper_job_results[job_id] = {'status': 'error', 'message': str(e)}



def enqueue_ai_paper_job(job_data):
    """
    Enqueues AI paper generation job.
    Uses Redis + RQ if connected; otherwise falls back to thread queue.
    """
    job_id = job_data['job_id']
    with paper_job_lock:
        paper_job_results[job_id] = {
            'status': 'queued',
            'progress': 15,
            'message': 'Queued in background processing pipeline...'
        }
    if REDIS_AVAILABLE and rq_paper_queue:
        try:
            rq_job = rq_paper_queue.enqueue(
                process_ai_paper_job,
                job_data,
                job_id=job_id,
                job_timeout=180
            )
            return job_id, 'rq'
        except Exception as e:
            app.logger.error(f"RQ enqueue failed ({e}). Reverting to thread queue.")
    ai_paper_thread_queue.put(job_data)
    return job_id, 'thread'



def ai_paper_thread_worker():
    """Fallback thread worker daemon."""
    while True:
        try:
            job_data = ai_paper_thread_queue.get()
            if job_data is None:
                break
            process_ai_paper_job(job_data)
        except Exception as e:
            app.logger.error(f"Error in thread worker: {e}")
        finally:
            ai_paper_thread_queue.task_done()



def _run_translation(lang_code):
    """Background worker: translates all UI strings via Gemini and caches them."""
    try:
        from ui_strings import UI_STRINGS
    except Exception as e:
        app.logger.error(f"Failed to import UI_STRINGS: {e}")
        try:
            with get_db() as _conn:
                _conn.execute(
                    "UPDATE translation_meta SET status='error', last_updated=CURRENT_TIMESTAMP WHERE lang_code=?",
                    (lang_code,)
                )
        except Exception:
            pass
        return
    gemini_key = _get_gemini_key()
    if not gemini_key:
        app.logger.error("Gemini API key not configured for translation")
        try:
            with get_db() as _conn:
                _conn.execute(
                    "UPDATE translation_meta SET status='error', last_updated=CURRENT_TIMESTAMP WHERE lang_code=?",
                    (lang_code,)
                )
        except Exception:
            pass
        return
    keys   = list(UI_STRINGS.keys())
    total  = len(keys)
    source_hash = hashlib.sha256(
        '|'.join(f'{k}={v}' for k, v in UI_STRINGS.items()).encode()
    ).hexdigest()
    conn = get_db()
    try:
        conn.execute(
            """INSERT OR REPLACE INTO translation_meta
               (lang_code, source_hash, status, progress, total_strings, translated_count, last_updated)
               VALUES (?, ?, 'in_progress', 0, ?, 0, CURRENT_TIMESTAMP)""",
            (lang_code, source_hash, total)
        )
        conn.commit()
        BATCH = 20
        translated_count = 0
        model_name = get_working_model(gemini_key) or 'gemini-1.5-flash-latest'
        lang_label_map = {
            'hi': 'Hindi', 'mr': 'Marathi', 'ta': 'Tamil',
            'te': 'Telugu', 'bn': 'Bengali', 'gu': 'Gujarati',
            'kn': 'Kannada', 'ml': 'Malayalam', 'pa': 'Punjabi',
        }
        lang_label = lang_label_map.get(lang_code, lang_code)
        for batch_start in range(0, total, BATCH):
            batch_keys = keys[batch_start:batch_start + BATCH]
            batch_vals = {k: UI_STRINGS[k] for k in batch_keys}
            prompt = (
                f"You are a professional educational software translator. "
                f"Translate these UI strings from English to {lang_label}. "
                f"Return ONLY a JSON object with the same keys, values translated. "
                f"Keep placeholders like {{{{name}}}} unchanged. "
                f"JSON to translate:\n{json.dumps(batch_vals, ensure_ascii=False)}"
            )
            try:
                import urllib.request, urllib.error
                req_body = json.dumps({
                    'contents': [{'parts': [{'text': prompt}]}],
                    'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 2048}
                }).encode()
                url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
                       f"{model_name}:generateContent?key={gemini_key}")
                req = urllib.request.Request(url, data=req_body,
                                             headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    result = json.loads(resp.read().decode())
                raw_text = result['candidates'][0]['content']['parts'][0]['text']
                # Strip markdown code fences if present
                raw_text = raw_text.strip()
                if raw_text.startswith('```'):
                    raw_text = raw_text.split('\n', 1)[1].rsplit('```', 1)[0]
                translated_batch = json.loads(raw_text)
                for k, v in translated_batch.items():
                    if k in batch_vals:
                        conn.execute(
                            "INSERT OR REPLACE INTO translation_cache (lang_code, string_key, translated) VALUES (?,?,?)",
                            (lang_code, k, v)
                        )
                translated_count += len(translated_batch)
                conn.commit()
            except Exception as e:
                app.logger.warning(f"Translation batch error ({lang_code}): {e}")
            progress = min(99, int((batch_start + BATCH) / total * 100))
            conn.execute(
                """UPDATE translation_meta SET progress=?, translated_count=?, last_updated=CURRENT_TIMESTAMP
                   WHERE lang_code=?""",
                (progress, translated_count, lang_code)
            )
            conn.commit()
            _time.sleep(1)  # Respect Gemini rate limits
        # Mark done
        conn.execute(
            """UPDATE translation_meta SET status='done', progress=100, translated_count=?,
               source_hash=?, last_updated=CURRENT_TIMESTAMP WHERE lang_code=?""",
            (translated_count, source_hash, lang_code)
        )
        conn.commit()
    except Exception as e:
        app.logger.error(f"Fatal error in _run_translation ({lang_code}): {e}")
        try:
            conn.execute(
                "UPDATE translation_meta SET status='error', last_updated=CURRENT_TIMESTAMP WHERE lang_code=?",
                (lang_code,)
            )
            conn.commit()
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass



def generate_and_store_question_explanation(q, db_conn=None):
    """
    Checks if a question already has an explanation. If so, returns it directly.
    Otherwise uses multi-provider AI to generate a concise 1-2 sentence educational explanation,
    stores it in SQLite questions.explanation immediately, and returns it.
    Guarantees AI is called at most once per question across all students.
    """
    if not q or not isinstance(q, dict):
        return ""
    qid = q.get('id')
    existing_exp = (q.get('explanation') or '').strip()
    if existing_exp and existing_exp.lower() != 'explanation not available':
        return existing_exp
    conn = db_conn or get_db()
    should_close = (db_conn is None)
    c = conn.cursor()
    if qid:
        c.execute("SELECT explanation FROM questions WHERE id=?", (qid,))
        row = c.fetchone()
        if row and row['explanation'] and row['explanation'].strip() and row['explanation'].strip().lower() != 'explanation not available':
            if should_close: conn.close()
            return row['explanation'].strip()
    q_text = (q.get('question') or '').strip()
    q_type = q.get('question_type') or 'MCQ'
    cor_ans = q.get('correct_answer') or ''
    opts_str = ""
    if q_type in ('MCQ', 'Assertion-Reason'):
        opts = []
        for opt_key in ['option_a', 'option_b', 'option_c', 'option_d']:
            v = q.get(opt_key) or ''
            if v:
                letter = opt_key.split('_')[1].upper()
                opts.append(f"{letter}) {v}")
        if opts:
            opts_str = "\nOptions:\n" + "\n".join(opts)
    prompt = f"""You are an expert teacher. Provide a concise, clear 1-2 sentence educational explanation for why this answer is correct.

Question: {q_text}{opts_str}
Correct Answer: {cor_ans}

CRITICAL RULES:
1. Explain clearly in 1-2 sentences why this answer is correct.
2. Return ONLY the concise explanation text. No markdown backticks, no JSON, no prefixes like "Explanation:" or "Answer:".
"""
    try:
        res_dict, provider, err = generate_ai_content(prompt, timeout=25)
        raw_text = ""
        if res_dict:
            raw_text = res_dict.get('candidates', [{}])[0].get('content', {}).get('parts', [{}])[0].get('text', '').strip()
        if raw_text.startswith('```'):
            raw_text = raw_text.strip('`').strip()
            if raw_text.startswith(('text', 'json', 'markdown')):
                raw_text = raw_text.split('\n', 1)[-1].strip()
        if raw_text.startswith('{') and raw_text.endswith('}'):
            try:
                parsed_json = json.loads(raw_text)
                if isinstance(parsed_json, dict):
                    raw_text = str(parsed_json.get('explanation') or parsed_json.get('solution') or raw_text).strip()
            except Exception:
                pass
        if (raw_text.startswith('"') and raw_text.endswith('"')) or (raw_text.startswith("'") and raw_text.endswith("'")):
            raw_text = raw_text[1:-1].strip()
        for pfx in ['Explanation:', 'Solution:', 'Analysis:', 'Reason:']:
            if raw_text.lower().startswith(pfx.lower()):
                raw_text = raw_text[len(pfx):].strip()
        if raw_text and qid:
            c.execute("UPDATE questions SET explanation=? WHERE id=?", (raw_text, qid))
            conn.commit()
            q['explanation'] = raw_text
            if should_close: conn.close()
            return raw_text
    except Exception as e:
        app.logger.warning(f"Failed to generate explanation for question {qid}: {e}")
    if should_close: conn.close()
    return ""



def batch_ensure_paper_explanations(questions, db_conn=None):
    """
    Checks questions in a test paper.
    If any question lacks an explanation, generates explanations in a single batch AI call
    (in chunks of up to 20 questions), updates SQLite questions.explanation immediately,
    and updates question dicts in-memory.
    Guarantees subsequent visits make ZERO AI calls.
    """
    if not questions:
        return
    missing = [q for q in questions if not (q.get('explanation') or '').strip() or q.get('explanation', '').strip().lower() == 'explanation not available']
    if not missing:
        return
    conn = db_conn or get_db()
    should_close = (db_conn is None)
    c = conn.cursor()
    chunk_size = 20
    for i in range(0, len(missing), chunk_size):
        chunk = missing[i:i+chunk_size]
        items_prompt = []
        for q in chunk:
            qid = q.get('id')
            q_text = (q.get('question') or '').strip()
            cor = q.get('correct_answer') or ''
            opts_summary = ""
            if q.get('question_type') in ('MCQ', 'Assertion-Reason', None):
                o_parts = []
                for k in ['option_a', 'option_b', 'option_c', 'option_d']:
                    val = q.get(k)
                    if val:
                        o_parts.append(f"{k[-1].upper()}:{val}")
                if o_parts:
                    opts_summary = f" [Options: {', '.join(o_parts)}]"
            items_prompt.append(f"- ID: {qid} | Question: {q_text}{opts_summary} | Correct Answer: {cor}")
        prompt = f"""You are an expert teacher. Provide a concise, clear 1-2 sentence educational explanation for why the correct answer is right for each of these questions:

{chr(10).join(items_prompt)}

OUTPUT RULE:
Return ONLY a valid JSON array of objects. No markdown backticks, no text before or after.
Format:
[
  {{"id": 123, "explanation": "1-2 sentence explanation here."}}
]
"""
        try:
            res_dict, provider, err = generate_ai_content(prompt, timeout=40)
            if res_dict:
                raw_text = res_dict.get('candidates', [{}])[0].get('content', {}).get('parts', [{}])[0].get('text', '').strip()
                if raw_text.startswith('```'):
                    raw_text = raw_text.strip('`').strip()
                    if raw_text.startswith(('json', 'text')):
                        raw_text = raw_text.split('\n', 1)[-1].strip()
                parsed = safe_json_loads(raw_text)
                if parsed and isinstance(parsed, list):
                    exp_map = {}
                    for item in parsed:
                        if isinstance(item, dict) and 'id' in item and 'explanation' in item:
                            try:
                                exp_map[int(item['id'])] = str(item['explanation']).strip()
                            except (ValueError, TypeError):
                                pass
                    for q in chunk:
                        qid = q.get('id')
                        if qid in exp_map and exp_map[qid]:
                            exp = exp_map[qid]
                            c.execute("UPDATE questions SET explanation=? WHERE id=?", (exp, qid))
                            q['explanation'] = exp
                    conn.commit()
        except Exception as e:
            app.logger.warning(f"Batch explanation generation failed for chunk: {e}")
    if should_close: conn.close()
