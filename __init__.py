"""NG8 Open WebUI prompt node."""
import asyncio
import base64
import io
import json
import os
import re
import time
from urllib import request, error, parse

import numpy as np
from PIL import Image

WEB_DIRECTORY = "./web"
DEFAULT = os.getenv("OPENWEBUI_URL", "").strip()
KEY = os.getenv("OPENWEBUI_API_KEY", "").strip()
EXTRA = os.getenv("OPENWEBUI_ALLOWED_URLS", "").split(",")


def clean(url):
    url = url.strip().rstrip("/")
    if not url or any(ord(c) < 33 or ord(c) > 126 or c in "\\?#@" for c in url):
        return ""
    try:
        p = parse.urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.port == 0:
            return ""
    except ValueError:
        return ""
    return url


def endpoint(override):
    if not KEY or not clean(DEFAULT):
        raise ValueError("Configure OPENWEBUI_URL (HTTPS) and OPENWEBUI_API_KEY before starting ComfyUI.")
    base = clean(override if override.strip() else DEFAULT)
    if not base or base not in {clean(x) for x in [DEFAULT] + EXTRA}:
        raise ValueError("Untrusted override. Add the exact HTTPS base URL to OPENWEBUI_ALLOWED_URLS at startup.")
    return base


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api(base, path, payload=None, timeout=15):
    body = None if payload is None else json.dumps(payload).encode()
    try:
        req = request.Request(base + path, body, headers={
            "Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
        opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
        with opener.open(req, timeout=timeout) as response:
            return json.load(response)
    except error.HTTPError as exc:
        exc.close()
        msg = f"Open WebUI HTTP {exc.code}. Check API permissions, model and endpoint."
    except Exception:
        msg = "Open WebUI connection or response failed. Check TLS, connectivity and timeout."
    raise RuntimeError(msg)


def catalog(override):
    base = endpoint(override)
    def ids(path):
        data = api(base, path)
        if isinstance(data, dict):
            data = data.get("data", data.get("items"))
        if not isinstance(data, list):
            raise ValueError("Unexpected catalog response.")
        return sorted({x["id"] for x in data if isinstance(x, dict)
                       and isinstance(x.get("id"), str) and x.get("is_active", True)
                       and KEY not in x["id"] and base not in x["id"]})
    return {"models": ids("/api/models"), "skills": ids("/api/v1/skills/")}


def picture(tensor):
    rgb = tensor.detach().cpu().float().numpy()
    image = Image.fromarray(np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = base64.b64encode(buf.getvalue()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}}


_SEC = r"(\d{1,5}(?:\.\d+)?)\s*-?\s*(?:s|secs?|seconds?)\b"

_TOTAL = re.compile(
    r"\b(?:total\s+)?(?:duration|(?:video|clip|animation)\s+length|runtime)"
    r"\s*(?:is|of|[:=])?\s*" + _SEC +
    r"|\b(?:video|clip|animation)\s+(?:lasts?|runs?|is)\s+(?:for\s+)?" + _SEC +
    r"|(?<![\w.])" + _SEC + r"\s+(?:video|clip|animation)\b"
    r"|(?:^|[!?;\n]|\.(?!\d))\s*" + _SEC + r"(?=\s*(?:[.!?;]|$))",
    re.I | re.M
)

_RANGE = re.compile(
    r"(?<![\w.])(\d{1,5}(?:\.\d+)?)\s*s?\s*[-\u2013\u2014]\s*" + _SEC,
    re.I
)


def resolve_duration(prompt, manual):
    """Resolve duration in seconds from explicit text or a timeline."""
    totals = {
        float(next(g for g in match.groups() if g))
        for match in _TOTAL.finditer(prompt)
    }

    source = "prompt"

    if not totals:
        end = 0.0

        for start, stop in _RANGE.findall(prompt):
            if float(start) != end or float(stop) <= end:
                break
            end = float(stop)
        else:
            if end:
                totals.add(end)
                source = "timeline"

    if len(totals) == 1:
        value = totals.pop()

        if value > 0:
            return float(value), source

    if manual is not None:
        return float(manual), "manual"

    return 4.0, "default"


class NG8OpenWebUI:
    CATEGORY = "NG8/Open WebUI"
    FUNCTION = "enhance"
    RETURN_TYPES = ("STRING", "STRING", "STRING", "FLOAT")
    RETURN_NAMES = ("enhanced_prompt", "original_prompt", "statistics", "duration")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "server_override": ("STRING", {"default": "", "placeholder": "Optional trusted HTTPS URL (shared in workflow)"}),
            "model": ("STRING", {"default": ""}),
            "skills": ("STRING", {"default": "", "placeholder": "Comma-separated skill IDs"}),
            "system_prompt": ("STRING", {"multiline": True, "default": "", "dynamicPrompts": False}),
            "user_prompt": ("STRING", {"multiline": True, "default": "", "dynamicPrompts": False}),
            "temperature": ("FLOAT", {"default": 0.3, "min": 0, "max": 2, "step": 0.05}),
            "thinking": ("BOOLEAN", {"default": False}),
            "max_tokens": ("INT", {"default": 512, "min": 1, "max": 65536}),
            "timeout": ("INT", {"default": 180, "min": 1, "max": 3600}),
            "bypass": ("BOOLEAN", {"default": False}),
            "cache": ("BOOLEAN", {"default": True})
        }, "optional": {
            "images": ("IMAGE",),
            "duration": ("FLOAT", {
                "forceInput": True,
                "min": 1,
                "tooltip": "Manual duration in seconds. Explicit prompt duration overrides this value."
            })
        }}

    @classmethod
    def IS_CHANGED(cls, cache=True, bypass=False, **kwargs):
        return 0 if cache or bypass else float("nan")

    def enhance(self, server_override, model, skills, system_prompt, user_prompt,
                temperature, thinking, max_tokens, timeout, bypass, cache,
                images=None, duration=None):

        seconds, duration_source = resolve_duration(user_prompt, duration)

        def finish(text, stats):
            if duration_source != "default":
                info = {"status": stats} if bypass else json.loads(stats)
                info["duration_seconds"] = seconds
                info["duration_source"] = duration_source
                stats = json.dumps(info)

            return {
                "ui": {
                    "ng8_preview": [text],
                    "ng8_stats": [stats]
                },
                "result": (text, user_prompt, stats, seconds)
            }
        if bypass:
            return finish(user_prompt, "Bypassed")
        base = endpoint(server_override)
        if not model.strip():
            raise ValueError("Choose a model using Refresh / select or enter a model ID.")
        start = time.monotonic()
        messages = []

        if duration is not None:
            system_prompt = system_prompt.rstrip() + (
                f"\nThe total video duration is {seconds:g} seconds. "
                "Ensure all described actions fit within this duration. "
                "Preserve explicitly supplied timestamps, action sequences, "
                "audio instructions, sound effects and directional cues. "
                "Do not extend the requested duration."
            )

        if system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt})
        content = user_prompt
        if images is not None:
            if images.ndim != 4 or images.shape[-1] not in (3, 4):
                raise ValueError("Expected an RGB or RGBA ComfyUI image batch.")
            if images.shape[0]:
                content = [{"type": "text", "text": user_prompt}]
                content.extend(picture(frame) for frame in images)
        messages.append({"role": "user", "content": content})
        payload = dict(model=model.strip(), messages=messages, stream=False,
                       skill_ids=list(dict.fromkeys(s.strip() for s in skills.split(",") if s.strip())),
                       temperature=temperature, think=thinking, max_tokens=max_tokens)
        data = api(base, "/api/chat/completions", payload, timeout)
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError
        except (KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError("No text returned. Check model access and output token limit.") from None
        if choice.get("finish_reason") == "length":
            raise RuntimeError("Response truncated. Increase max_tokens.")
        if text.lstrip().startswith("<think>"):
            text = text.partition("</think>")[2]
            if not text.strip():
                raise RuntimeError("No final answer after thinking. Increase max_tokens.")
        usage = data.get("usage") or {}
        stats = json.dumps({"seconds": round(time.monotonic()-start, 3),
            **{k:v for k,v in usage.items() if k in ("prompt_tokens","completion_tokens",
            "response_token/s","total_tokens","prompt_eval_duration","eval_duration")
            and isinstance(v,(float,int))}})
        return finish(text.strip(), stats)


NODE_CLASS_MAPPINGS = {"NG8OpenWebUI": NG8OpenWebUI}
NODE_DISPLAY_NAME_MAPPINGS = {"NG8OpenWebUI": "NG8 Open WebUI"}

try:
    from server import PromptServer
except ImportError:
    PromptServer = None

if PromptServer is not None and getattr(PromptServer, "instance", None) is not None:
    from aiohttp import web

    @PromptServer.instance.routes.post("/ng8-openwebui/catalog")
    async def catalog_route(req):
        try:
            body = await req.json()
            result = await asyncio.to_thread(catalog, body.get("override", ""))
            return web.json_response(result)
        except (ValueError, RuntimeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception:
            return web.json_response({"error": "Catalog unavailable."}, status=400)
