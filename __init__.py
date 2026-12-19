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



def split_h3_prompt(text):
    """Separate persistent H3 conditioning from temporal actions."""

    clock = r"\d+(?:\.\d+)?\s*s"

    cue = re.compile(
        rf"^(?:{clock}\s*:|\[\s*{clock}\s*[-\u2013\u2014]\s*{clock}\s*\]\s*:?)",
        re.I
    )

    header = re.compile(
        r"^(?:integrated_multimodal_description|overall_soundscape|"
        r"non[-_]diegetic_music|audio|visual identity)\s*:",
        re.I
    )

    scene = []
    schedule = []
    active = False

    for raw in text.splitlines():
        line = raw.strip()

        if line.startswith(chr(96) * 3):
            continue

        clean = re.sub(
            r"^[-*\u2022]\s+", "", line
        ).replace("**", "").strip()

        if re.fullmatch(r"Timeline\s*:", clean, re.I):
            active = False
            continue

        if re.fullmatch(
            r"(?:Total\s+)?Duration\s*:\s*"
            r"\d+(?:\.\d+)?\s*(?:s|seconds?)\.?",
            clean,
            re.I
        ):
            continue

        match = cue.match(clean)

        if match:
            label = re.sub(r"\s+", "", match.group())
            label = label.replace("\u2013", "-")
            label = label.replace("\u2014", "-").lower()

            if label.startswith("["):
                label = label.rstrip(":")

            action = clean[match.end():].strip()

            schedule.append(
                (label + " " + action).rstrip()
            )

            active = True

        elif header.match(clean):
            active = False

            clean = re.sub(
                r"^non-diegetic_music",
                "non_diegetic_music",
                clean,
                flags=re.I
            )

            scene.append(clean)

        elif active and line:
            schedule[-1] += " " + line

        elif not active:
            scene.append(raw)

    if not schedule:
        return text, ""

    global_prompt = "\n".join(scene).strip()
    prompt_schedule = "\n".join(schedule).strip()

    return global_prompt, prompt_schedule


class NG8OpenWebUI:
    CATEGORY = "NG8/Open WebUI"
    FUNCTION = "enhance"
    RETURN_TYPES = ("STRING", "STRING", "STRING", "FLOAT", "STRING", "STRING", "INT")
    RETURN_NAMES = ("enhanced_prompt", "original_prompt", "statistics", "duration", "global_prompt", "prompt_schedule", "window_frames")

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
            "cache": ("BOOLEAN", {"default": True}),
            "window_frames": ("INT", {
                "default": 124,
                "min": 73,
                "max": 362,
                "step": 17,
                "tooltip": "Manual window size when auto_window is disabled. Limited by max_window_frames."
            })
        }, "optional": {
            "auto_window": ("BOOLEAN", {
                "default": True,
                "tooltip": "Automatically calculate H3 window size from video duration. When enabled, window_frames is the maximum allowed window size."
            }),
            "max_window_frames": ("INT", {
                "default": 192,
                "min": 73,
                "max": 362,
                "step": 17,
                "tooltip": "Maximum temporal window your GPU handles comfortably at the selected resolution. Applies to automatic and manual modes. 124 = 5.17s, 192 = 8s, 243 = 10.13s, 362 = 15.08s."
            }),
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
                images=None, duration=None, window_frames=124, auto_window=True, max_window_frames=192):

        seconds, duration_source = resolve_duration(user_prompt, duration)


        # NG8 automatic temporal window sizing
        fps = 24
        carry_prefix_frames = 39
        skip_tail_frames = 17
        overlap = carry_prefix_frames + skip_tail_frames

        frames = max(5, round(seconds * fps))
        frames += (5 - frames) % 17


        # NG8 hardware-aware temporal sizing
        cap = max_window_frames

        valid = range(73, 363, 17)

        if cap not in valid or (
            not auto_window and window_frames not in valid
        ):
            raise ValueError(
                "Use 73 to 362 frames in increments of 17."
            )

        overlap = 56

        def windows(size):
            stride = size - overlap
            return max(
                1,
                (frames - overlap + stride - 1) // stride
            )

        if auto_window:
            window_frames = next(
                w for w in valid
                if windows(w) == windows(cap)
            )

        elif window_frames > cap:
            print(
                f"[NG8 Temporal] Manual window {window_frames} "
                f"limited to GPU maximum {cap}"
            )
            window_frames = cap

        step = window_frames - overlap
        window_count = windows(window_frames)

        print(
            f"[NG8 Temporal] Duration: {seconds:g}s | "
            f"Frames: {frames} | "
            f"Max: {cap} | "
            f"Window: {window_frames} | "
            f"Windows: {window_count} | "
            f"Auto: {auto_window}"
        )


        # NG8 frame-aware temporal scheduling
        # 24 FPS, prefix 39, skip_tail 17, full final window

        def ng8_cues(n=0):
            spans = []
            prev = 0

            for i in range(window_count):

                end = min(
                    frames,
                    window_frames + i * step
                )

                stop = min(
                    round(seconds * 24),
                    end - (17 if end < frames else 0)
                )

                spans.append(
                    (prev, max(1, stop - prev))
                )

                prev = end - (
                    1 if window_frames == 73 else 0
                )

            counts = [1] * len(spans)

            target = n or max(
                len(spans),
                round(seconds / 2.5)
            )

            # Allocate additional actions according to
            # available generation time in each window.

            for _ in range(target - len(spans)):

                k = max(
                    range(len(spans)),
                    key=lambda j: spans[j][1] / counts[j]
                )

                counts[k] += 1

            return [
                f"{(a + j * width // count)/24:.4f}"
                .rstrip("0").rstrip(".") + "s:"
                for (a, width), count in zip(spans, counts)
                for j in range(count)
            ]

        manual = split_h3_prompt(user_prompt)[1]

        def finish(text, stats):

            scene, schedule = split_h3_prompt(text)

            if manual:

                # Explicit user timing takes priority.
                schedule = manual

            elif not bypass and window_count > 1:

                rows = schedule.splitlines()

                if len(rows) < window_count:
                    raise ValueError(
                        "NG8 needs at least one timed action "
                        "per window. Check the model output "
                        "or supply explicit timestamps."
                    )

                labels = ng8_cues(len(rows))

                actions = [
                    re.sub(
                        r"^(?:\d+(?:\.\d+)?s:|\[[^]]+\])\s*",
                        "",
                        x
                    )
                    for x in rows
                ]

                if (
                    any(not x for x in actions)
                    or len(set(labels)) != len(labels)
                ):
                    raise ValueError(
                        "NG8 invalid or crowded timed actions."
                    )

                schedule = "\n".join(
                    t + " " + a
                    for t, a in zip(labels, actions)
                )

            # A single window bypasses H3's timeline
            # processing. Restore complete conditioning.

            if window_count == 1:

                if schedule:
                    scene = (
                        scene
                        + "\n\nTimeline:\n"
                        + schedule
                    )

                    schedule = ""

                print(
                    "[NG8] One window: complete conditioning"
                )

            elif schedule:

                print(
                    "[NG8] Effective schedule:\n"
                    + schedule
                )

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
                "result": (text, user_prompt, stats, seconds, scene, schedule, window_frames)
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

        # NG8 dynamic temporal generation awareness
        if frames > window_frames:
            system_prompt = system_prompt.rstrip() + (
                f"\n\nTEMPORAL GENERATION AWARENESS\n"
                f"Video duration: {seconds:g} seconds.\n"
                f"Frame rate: {fps} FPS.\n"
                f"Total generated frames: {frames}.\n"
                f"Temporal window size: {window_frames} frames "
                f"({window_frames / fps:.2f} seconds).\n"
                f"Estimated window count: {window_count}.\n"
                f"Carried motion: {carry_prefix_frames} frames.\n"
                f"Normal window advancement: {step / fps:.2f} seconds.\n"
                "The final window may overlap more.\n"
                "Plan natural choreography across overlapping windows. "
                "Allow complex actions and transformations sufficient "
                "time to develop. Maintain physical continuity, "
                "subject identity and established motion. "
                "Avoid restarting completed actions. "
                "Keep all persistent visual characteristics in the "
                "global description before the first timestamp. "
                "Use absolute timestamps in seconds throughout the "
                "entire video. Never reset timestamps between windows. "
                "Preserve every explicitly supplied timestamp. "
                "When timestamps are absent, create a logical timeline "
                "using one timestamped action per line in 0s: format. "
                "Never start a new action at the video endpoint. "
                "Do not include frame counts, generation windows or "
                "internal calculations in the finished prompt."
            )


        if window_count > 1 and not manual:

            system_prompt += (
                "\nFor this render use these exact cue "
                "labels in order: "
                + " ".join(ng8_cues())
                + "\nWrite a persistent visual description "
                "first, including subject, setting, camera "
                "and ongoing motion. "
                "Then write one action per label on its "
                "own line. Advance the action only once. "
                "End on a visible pose. "
                "Put general audio fields on separate "
                "lines after the actions."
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
