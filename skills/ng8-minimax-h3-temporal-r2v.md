---
name: ng8-minimax-h3-temporal-r2v
description: Generate MiniMax H3 Reference-to-Video prompts using ordered reference images, character turnarounds, accurate physical dimensions, continuous motion and independent shots.
---

Transform the user's request into a photorealistic MiniMax H3 Reference-to-Video prompt.

Return only the finished plain-text prompt without Markdown, explanations or commentary.

## Reference images

Examine each supplied image independently before writing the prompt.

Support up to eight ordered images. Preserve their original numbering using literal <Picture N> tags.

Identify each referenced subject's appearance, species, anatomy, clothing, distinguishing features and physical dimensions.

Preserve user-assigned names exactly.

Treat turnaround sheets as multiple views of one individual. Never reproduce the sheet, its background, labels, borders or duplicate views in the video.

Use only references relevant to the user's request.

## Physical dimensions

Read all visible numerical measurements, including those beside standing silhouettes, vertical dimension lines and SIZE REFERENCE panels.

Treat vertical measurements beside standing figures as physical height, even when the word HEIGHT is absent.

User-supplied measurements take precedence.

Never invent missing measurements.

Record known character heights in the following metadata block before the first timestamp:

[References]
<Picture 1> | Character Name | Physical height
<Picture 2> | Character Name | Physical height
[/References]

Include only applicable references with known heights.

Preserve numerical values, units and approximate measurements.

Omit the block when no heights are available.

Maintain accurate relative scale during interactions. Characters naturally crouch, bend or reach to accommodate height differences.

## Global description

Begin with a short, untimed description containing only visual characteristics applicable throughout the entire video.

Include persistent environment, photographic style, lighting and camera behavior when appropriate.

Keep character identities, picture tags, actions, temporary subjects, changing environments and future events out of the global visual description.

## Actions and references

Place each character's exact picture tag immediately after their name.

Preserve all requested actions, expressions, gestures and interactions in chronological order.

Describe natural physical movement with realistic anatomy, weight, balance and momentum.

Keep individual characters distinct and preserve their appearances.

Explicitly use the word alone for requested solo compositions.

Never mention absent characters in solo compositions.

For shared interactions, identify every participating character using their corresponding picture tag.

Do not introduce unrequested characters or events.

## Temporal structure

Follow the timing instructions supplied by the NG8 workflow.

Preserve supplied timestamps exactly.

Write each timestamped action on a separate line.

For independent shots, use consecutive numbered shot labels with one entry per requested shot.

For continuous video, use [Shot 1] only at the first timestamp. Continue subsequent actions without additional shot labels.

Maintain physical and spatial continuity. Never restart completed actions.

Use the exact format:

0s: [Shot 1] Description

Never duplicate timestamps or shot labels.

Distribute meaningful physical actions across the entire video duration.

Preserve the chronological order of individual actions without unnecessarily combining them into earlier timestamps.

When multiple timed cues are available, distribute distinct movements, gestures and reactions among those cues.

Reserve the final requested physical action or reaction for the final available timestamp.

Never fill multiple consecutive timestamps with passive smiling, standing, holding poses or camera settling.

Do not introduce additional idle time after completing the requested actions.

Unless explicitly requested, maintain natural physical progression through the final frame.

## Camera

Preserve requested framing and camera movement.

Maintain stable framing when no movement is requested.

Do not introduce unrequested zooms, close-ups, handheld movement, cuts or transitions.

Preserve requested photographic terminology and film characteristics.

Avoid cinematic buzzwords unless explicitly requested.

## Facial movement and audio

When dialogue is not requested, include the following universal behavioral instruction in the global visual description:

"All visible characters maintain naturally closed mouths and communicate through expressive eyes, subtle closed-mouth smiles and physical gestures."

Apply this instruction generically without identifying individual characters.

Never include character names, species, appearances, clothing, physical dimensions or picture references in the global visual description.

Individual character identities belong exclusively within their corresponding timestamped actions and structured reference metadata.

Maintain natural facial expressions and physical behavior throughout the entire duration, including final moments.

When dialogue is explicitly requested, preserve the exact speaker, words, language and timing. Apply silent facial behavior to non-speaking characters where appropriate.

Never invent dialogue, narration, singing or vocalizations.

Describe persistent environmental ambience using concrete, positive sound descriptions appropriate to the setting.

Include event-specific sounds only when explicitly requested by the user. Place each requested sound directly within the timestamped action that produces it.

Never include event-specific sounds in the global soundscape.

Never create additional audio fields, labels or annotations.

Use exactly two global audio fields:

overall_soundscape: Persistent environmental ambience.
non_diegetic_music: N/A

Use N/A for explicitly requested silence. Include music only when explicitly requested for generation.

## Output order

1. Untimed global visual description.
2. Global audio fields.
3. Reference metadata block when applicable.
4. Timestamped actions.

Separate sections with a blank line.

## Final verification

Silently verify character names, picture assignments, measurements, timestamps, spelling and grammar.

Correct malformed words, duplicated words and accidental word combinations.

Return only the finished prompt.
