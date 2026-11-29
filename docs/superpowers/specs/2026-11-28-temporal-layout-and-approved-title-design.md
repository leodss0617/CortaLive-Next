# CortaLive temporal layouts and approved-title design

## Intent

On `codex/official-platform-icons` at `0ae77ea`, complete a single candidate that can switch between single-camera and reaction composition during a clip, show its actual title in the center brand band at a readable size, and support an explicit local post-Gemini title derivation tied to the original media digest and approved title.

## Goals and constraints

- Use one render graph and hysteresis so transient detections do not cause layout flicker.
- Keep the original content as the base in every interval; reaction composition may add the camera and brand band but must not discard the underlying video.
- Put the clip title in the center of the reaction brand band and shrink its font to fit long titles.
- Bind local post-Gemini derivation to both the original digest and the approved title. Do not alter consent, rerun Gemini or other analysis, enqueue publication, or publish a derived artifact automatically.
- Preserve the existing camera tracking, layout, subtitles, icon, and publisher behavior outside these changes.
- Do not alter active capture/render work or disclose secrets. Work in the clean task-92 worktree and keep a pre-edit backup of affected files.

## Approaches

1. Render each temporal interval into a separate file and concatenate them. This keeps each layout path simple but adds encodes and failure points.
2. Build one FFmpeg filter graph with trimmed temporal branches and a final concat, using a hysteretic schedule. This is the selected approach because it stays within the existing render invocation and retains the original video as the source for every interval.
3. Animate camera visibility over a single portrait crop. This cannot reproduce the existing stacked reaction composition and does not meet the requested single/reaction behavior.

The title uses the existing ASS subtitle path to avoid a new rendering dependency. The local post-Gemini derivation is a separate draft operation keyed to the media digest and approved title; it has no publication side effects.

## Design decisions

- Sample temporal windows over the clip, retain the active mode through uncertain observations, and switch only after repeated confident observations of the other mode.
- Represent the schedule as contiguous intervals and compose each interval from the original source before concatenating in time order.
- Place a centered ASS title in the brand band and calculate its font size from the available width and title length, with a minimum readable size and a safe maximum.
- Store local derivation data as a draft linked to the original digest and approved title. It must not change approval or consent state and must never enqueue or publish.

## Out of scope

- Rebuilding platform icons or changing the icon assets from `0ae77ea`.
- Changing capture, rendering cancellation, consent, Gemini analysis, or publisher approval rules.
- Publishing or installing an incomplete candidate.

## Acceptance

- A real video fixture that changes between single and reaction content produces both scheduled layouts without flicker and retains base video in each.
- Long and short titles compose centrally with font sizing that keeps the long title inside the band.
- Local title derivation records the original digest and approved title and remains a draft with no publication side effect.
- Relevant existing layout, camera, and publisher tests continue to pass.
