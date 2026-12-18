# NG8 Open WebUI for ComfyUI

Extract ComfyUI-NG8-OpenWebUI directly under custom_nodes. Requires the existing ComfyUI Python packages numpy, Pillow and aiohttp. No pip install required.

## Connection

Set `OPENWEBUI_URL` and `OPENWEBUI_API_KEY` in your ComfyUI launcher before startup. For optional Windows credential storage, run ./setup.ps1 from this directory once. Enter the Open WebUI HTTPS base URL including the port, without /api, and a personal API key. The URL and Windows DPAPI-protected secret are stored outside the node under %LOCALAPPDATA%/NG8-OpenWebUI/settings.json. Use the same Windows user and machine at startup. Run setup again to rotate credentials.

Call startup.ps1 with the PowerShell call operator & before launching ComfyUI in the same process. Alternatively set OPENWEBUI_URL and OPENWEBUI_API_KEY in the launcher environment yourself. Restart ComfyUI after changes. Startup puts the decrypted key in process memory and the environment. Only use trusted nodes and trusted users on this ComfyUI instance. Anyone able to queue this node can use your configured Open WebUI account. Prefer a limited account with model, skills and chat access.

Leave server_override empty for sharing. An explicit override is saved in the workflow. Only exact HTTPS base URLs in OPENWEBUI_URL or comma-separated OPENWEBUI_ALLOWED_URLS can receive the same key. No redirects, proxies or self-signed certificate bypass. Model names, selected skill IDs, prompts and ordinary inputs can appear in workflows and output metadata. Check other nodes separately before publishing.

## Use

Restart and refresh the browser. Add NG8 → Open WebUI → NG8 Open WebUI. Click Refresh / select model and skills. Pick a model explicitly and check any number of skills. Apply. You can also type model and comma-separated skill IDs directly. If you change servers, refresh the list and clear stale selections. The list refreshes only on click.

Enter your system prompt and user prompt. Connect enhanced_prompt to the downstream text encoder. Additional outputs include original_prompt, duration and statistics (JSON, elapsed seconds, optional server usage including duration fields in nanoseconds). Execution requires a connected downstream output such as a text display. Preview displays the returned prompt. Bypass returns the original prompt without requesting a completion. Cache uses ComfyUI input caching. Disable it to force a fresh completion after remote skill edits. Refreshing the catalog alone does not invalidate a cached result.

Optional images are sent as ordered PNGs. Connect one image or a batch to `images`. The node sends each frame in batch order. Leave it disconnected for text only. Use the system prompt to define each image’s role. No automatic resizing. Thinking and max_tokens are sent as request parameters and provider support can vary. Timeout applies to network operations. Truncated responses flagged by the server raise an error.

## Automatic video duration

Available starting with v1.1.0.

NG8 Open WebUI automatically extracts video duration from the original user prompt and passes the resolved duration to downstream video generation nodes.

Duration detection runs locally in Python without additional language model requests.

### Inputs and outputs

| Name | Direction | Type | Purpose |
|---|---|---|---|
| duration | Optional input | FLOAT | Existing manual duration control |
| duration | Output | FLOAT | Resolved duration in seconds |

Existing output positions are preserved.

### Duration priority

1. Explicit total duration in the original user prompt.
2. Final endpoint of a continuous timestamp sequence beginning at zero.
3. Connected manual duration input.
4. Default duration of 4.0 seconds.

Fractional durations are supported without integer rounding.

### Examples

| Manual | User prompt | Output |
|---|---|---|
| 4.0 | A dog runs across a field. 6 seconds. | 6.0 |
| 4.0 | Create an 8-second video. | 8.0 |
| 4.0 | Duration: 5.5s | 5.5 |
| 4.0 | 0.0-2.0s: Smile. 2.0-5.5s: Laugh. | 5.5 |
| 4.0 | He pauses for 2 seconds. | 4.0 |
| 6.0 | A dog runs across a field. | 6.0 |

Conflicting explicit durations fall back to the manual input or default.

### Workflow integration

Connect an existing FLOAT duration control to the optional duration input.

Connect the duration output to your existing duration calculation or frame-count node.

Connect enhanced_prompt to the appropriate text encoder.

Existing FPS calculations and model-specific frame calculations remain unchanged.

When the manual duration input is connected, the resolved duration is also supplied to the language model to help keep requested actions within the available video length.

Duration detection remains available when prompt enhancement is bypassed.

### Duration indicator

The node displays the resolved duration and its source after execution.

| Color | Source |
|---|---|
| Green | Explicit prompt duration |
| Blue | Manual duration |
| Yellow | Timestamp timeline |
| Gray | Default or unavailable |

### Statistics

The statistics output includes the following fields when a duration source is available:

- duration_seconds: Resolved video length in seconds.
- duration_source: Prompt, manual or timeline.

The existing seconds field represents request processing time.

### Audio preservation

Duration-aware enhancement includes additional instructions to preserve explicit timestamps, action sequences, audio instructions, sound effects and directional cues.

### Updating

Restart ComfyUI and hard-refresh the browser after updating.

Existing workflows can continue using the original outputs without connecting the optional duration input.

## Example prompts

Turbo 6-step

    Write a MiniMax H3 video prompt. Treat supplied images as first and last frames. Return only the finished prompt.

Vantage Loader

    Write a MiniMax H3 video prompt. Treat supplied images as visual references, not first or last frames. Return only the finished prompt.

Suggested skills are ng8-minimax-h3, ng8-video and ng8-characters. Camera defaults belong in the skill.

## Smoke test

Use a text display before connecting an expensive workflow. Test bypass, then a short text request, then two distinct stills with a request to describe each in order. Verify that a saved workflow with blank override has no connection details. For removal, remove the startup call and node folder, revoke the key and remove the local settings file.
