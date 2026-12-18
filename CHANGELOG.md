# Changelog

## 1.1.0 - 2026-12-18

### New features

- Automatic video duration detection from the original user prompt.
- Optional FLOAT duration input for existing manual workflow controls.
- FLOAT duration output with fractional-second support.
- Continuous timestamp timeline detection.
- Color-coded duration source indicator.
- Duration source and resolved seconds in execution statistics.
- Duration-aware prompt enhancement.
- Additional instructions for preserving audio cues and timestamps.

### Workflow compatibility

- Existing output positions preserved.
- Optional duration input maintains existing workflow compatibility.
- Duration detection works when enhancement is bypassed.
- Existing frame-count and FPS calculations remain unchanged.
- No additional Python dependencies.
- No additional language model requests for duration detection.

### Installation

Update through Git or extract the GitHub release source archive under ComfyUI/custom_nodes.

Restart ComfyUI and hard-refresh your browser after updating.
