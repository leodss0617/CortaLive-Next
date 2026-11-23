# Render status, navigation drawer, and clip cards implementation plan

> Execute autonomously in the existing Termux runtime; use test-first changes and preserve active capture state.

**Goal:** Remove stale/incorrect render notices, provide a usable side drawer on small Android screens, and lay out clip metadata without overlap.

**Architecture:** The render queue owns task identity and cancellation of a manual mark only; its state is exposed through the existing status response. The UI uses one accessible drawer instead of the horizontal tab row and stores the active tab in session storage. Clip cards get distinct semantic blocks and responsive CSS; the approved video modal remains unchanged.

**Tech Stack:** Existing Python/SQLite render queue, authenticated HTTP API, HTML/CSS/JavaScript WebView.

## Global constraints

- Do not stop the engine, capture workers, or any live to remove a render notice.
- Cancel only a manual render task if its queue entry or active process is present.
- Persist cancelled marks as `cancelled`; startup recovery must not requeue them.
- Preserve the existing player modal and render/layout modules for video composition.
- Keep the five named destinations and Settings accessible through the drawer.

## Tasks

1. Add failing tests for manual render cancellation, stale progress clearing, manual/automatic labels, drawer navigation/back handling, clip-card structure, and responsive metadata.
2. Implement targeted manual-task cancellation and safe subprocess polling; test canceling a queued task and signaling one active task without touching automatic jobs.
3. Replace horizontal tabs with the drawer; persist active destination and close on outside tap, selection, Escape, or Android history back.
4. Render clip streamer/title/origin/date/duration/score as distinct blocks with responsive wrapping; keep all card actions and the large player.
5. Run the full test suite, JS/Python syntax checks, authenticated runtime/API checks, inspect active jobs before syncing, review diff, commit, and push.
