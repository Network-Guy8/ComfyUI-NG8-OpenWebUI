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


## MiniMax H3 temporal generation in v1.2.0

The three new outputs follow the original four. Existing workflows can continue using `enhanced_prompt`. For [MiniMax H3 Long Generation](https://github.com/mo-akkakk/ComfyUI-MiniMaxH3-TemporalWindow-SpatialTiles), connect the outputs below.

| NG8 output | Destination |
|---|---|
| `global_prompt` | Image to Video → `prompt` |
| `prompt_schedule` | Long Generation → `prompt_schedule` |
| `window_frames` | Long Generation → `window_frames` |
| `duration` | Total frame calculation |
| `enhanced_prompt` | Optional preview before automatic retiming |

Route CLIP through Long Generation into Image to Video. Use the Long Generation model output for sampling. Feeding the full enhanced text into both prompt inputs can repeat the story in each window.

### Window settings

NG8 assumes 24 fps, prefix mode with 39 carried frames, `skip_tail` enabled and `short_final_window` disabled. It cannot inspect downstream settings. Changing them can affect timing. Enable `continuous_shot` for an uninterrupted take.

Connect duration to input `a` of a Math Expression node. Send the integer result to the Image to Video length input.

    max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17

| Control | Default | Behavior |
|---|---|---|
| `auto_window` | On | Chooses the smallest window that achieves the minimum window count under the cap. |
| `max_window_frames` | 192 | Limits both modes. Choose a value tested at your resolution. |
| `window_frames` | 124 | Manual size when automatic sizing is off. |

Both frame controls accept 73 through 362 in steps of 17. The cap applies to each window. The node does not measure available VRAM.

| Duration | Total frames | Automatic size at cap 192 | Windows |
|---|---|---|---|
| 8s | 192 | 192 | 1 |
| 10s | 243 | 158 | 2 |
| 20s | 481 | 175 | 4 |
| 30s | 736 | 192 | 5 |

### Test the timeline

Enable bypass to test the splitter locally with this prompt.

    Duration: 10 seconds
    [Shot 1] Locked wide shot of a sunlit studio. A potter sits beside a spinning wheel.
    0s: The potter centers a lump of clay.
    3s: Both thumbs press into the center.
    6.6s: The potter draws the clay upward into a narrow vase.
    8.3s: The potter lifts both hands away as the vase rotates.
    overall_soundscape: A quiet motor and wet clay.
    non_diegetic_music: N/A

Keep enduring visual details above the cues. Use one action per line with absolute times such as `3s: Lift the lid.` or `[3s-5s] Lift the lid.` Supply total duration explicitly when using start times alone.

For **one window**, global_prompt contains the complete scene and timeline. The schedule output is empty. For **multiple windows**, global_prompt carries the scene and audio while prompt_schedule carries the actions. Explicit user cues take priority over generated cues.

With enhancement enabled and no explicit timestamps, NG8 supplies timing cues to the model for multi-window jobs and retimes the returned actions. If the model returns fewer timed lines than windows, add actions or supply an explicit schedule. Bypass skips the model and cannot invent actions.

Check the console for `[NG8 Temporal]` and the effective schedule, or attach text displays to both split outputs. Restart ComfyUI and refresh the browser after upgrading.

## Install the MiniMax H3 reference-to-video skill

The [R2V skill](skills/ng8-minimax-h3-temporal-r2v.md) helps a vision model turn ordered images and a written scene into timed actions. It supports continuous takes and independent shots. Installing the ComfyUI node alone does not install the skill on your Open WebUI server.

1. Open the skill link above and select **Raw** to see the complete Markdown source.
2. In Open WebUI, open **Workspace → Skills** and create a skill. Use `ng8-minimax-h3-temporal-r2v` as its name and ID where editable. Copy the description from the header and paste the instructions below the closing `---` into the content field. Save the skill.
3. In ComfyUI, click **Refresh / select model and skills** on NG8 Open WebUI. Choose a vision model, explicitly select the R2V skill and click **Apply**. Leave bypass off. Disable caching for the first run after a skill edit.
4. Supply up to eight images in the same order to the prompt node and H3 reference inputs. Use one line per image assignment. Check the effective schedule for the expected picture numbers.

### Try a continuous take

```text
Duration: 15 seconds
Image 1 is Pip.
Image 2 is Rowan.

One continuous shot in a sunny clearing. Pip waves to the right.
Rowan walks in and waves back. Rowan crouches for a high five.
Pip taps Rowan's palm, lowers a paw and blinks as Rowan nods.
Gentle wind in the leaves. Both characters remain silent throughout. No music.
```

The skill guides prompt writing. Independent window splicing, per-shot image filtering and per-window height insertion in the tested workflow rely on separate changes to the MiniMax H3 Temporal Window node. Those patches are not included here.
