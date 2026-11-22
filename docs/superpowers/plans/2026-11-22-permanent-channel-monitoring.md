# Permanent Channel Monitoring Implementation Plan

> Execution method: implement inline, autonomously, with test-first changes.

**Goal:** Persist channel registrations and automatically detect, queue, capture, and label future broadcasts without changing approved render or player behavior.

**Architecture:** Add a channel repository and polling supervisor beside the existing engine. Keep `jobs` as individual capture records and add durable channel/broadcast tables; use the existing three worker threads as the capture concurrency limit. Store source snapshots on clips so removing a channel never changes old clip attribution.

**Tech Stack:** Python 3.14/SQLite, existing yt-dlp/Streamlink/FFmpeg stack, existing authenticated HTTP API, HTML/CSS/JavaScript WebView, existing Android share/download bridge, Termux shell scripts.

**Spec:** User request in this conversation.

## Global Constraints

- Preserve the existing jobs, clips, marks, layouts, render queue, player modal, Android bridge, and user data.
- Permit more registered channels than three; run no more than three captures concurrently.
- Never requeue a manually stopped broadcast while its stream ID is unchanged.
- Do not claim live platform access is validated without real authorized access.
- Do not restart the motor until the existing database reports no active jobs.

## Review Focus

- A restart during an active broadcast must reconcile the same stream and avoid duplicate jobs.
- A manual stop must suppress only that broadcast; a later stream ID may start normally.
- Pause/resume, remove, and historical clips must not delete or misattribute user media.
- Poll failures and rate limits must back off while leaving visible error state.
- Offline channels and unresolved platform metadata must not be falsely marked live.

### Task 1: Database and channel identities
- Add additive SQLite migrations for `channels`, `channel_streams`, and clip origin columns.
- Implement strict platform channel URL parsing and extractor-backed identity resolution.
- Test migrations against the existing schema, duplicate IDs, invalid/video URLs, and old clips.

### Task 2: Polling supervisor and capture queue
- Implement injected provider/scheduler interfaces with per-channel interval, jitter, bounded retry/backoff, startup reconciliation, and one in-flight check per channel.
- Queue one existing engine job per stable stream ID; preserve three worker threads and add suppression for manual stop.
- Test offline/live/offline, restart reconciliation, duplicate suppression, pause/resume, retries, 3 active slots plus FIFO queue.

### Task 3: Authenticated API and mobile channel screen
- Add add/list/rename/edit/pause/resume/stop/remove APIs; removal requires explicit confirmation and preserves broadcast history/clips.
- Add a responsive Canais tab, capacity indicator, offline-engine state, timestamps, current duration, clip count, and clear platform validation labels.
- Keep existing one-off monitoring and live controls unchanged.

### Task 4: Clip provenance and modal actions
- Store channel ID/name/platform/stream ID/date snapshots on new clips and neutral titles when context is unavailable.
- Show explicit unknown origin for old clips; add modal origin, native share/download, confirmed delete without closing for non-destructive actions.
- Test API metadata, legacy clips, and Android/browser player action contracts.

### Task 5: Termux continuity and verification
- Make the existing server/watchdog startup idempotent, rotate logs, provide an optional Termux:Boot installer and battery/background guidance.
- Run all repository/runtime tests, isolated lifecycle simulations, database migration backup/restore checks, and service health checks.
- Sync/restart only with zero active captures; commit and push without force.
