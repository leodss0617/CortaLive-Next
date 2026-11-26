# Modo CortaLive Implementation Plan

> **For agentic workers:** Native execution in this session; steps use checkbox syntax.

**Goal:** Add an opt-in, device-aware resource mode that reports memory and defers heavy CortaLive work without interrupting capture or losing queued marks.

**Architecture:** Add a small Python resource coordinator that reads aggregate `/proc/meminfo`, accounts only for the engine and its descendants, persists only CortaLive-owned preferences, and applies pause/resume hysteresis to the existing render worker. Expose the state through authenticated API status and a Settings view in the existing WebView UI.

**Tech Stack:** Python 3, existing HTTP API, vanilla JavaScript/CSS, Android WebView.

**Spec:** User request in this conversation (Redmi Note 13 Pro 4G, opt-in mode, preserve capture/queue/fallbacks, no third-party app control).

## Global Constraints

- Mode defaults off; never stop, cancel, or block capture and never drop a durable manual mark.
- Distinguish physical RAM from swap; collect no other-app data or names.
- Keep Whisper Base/Small and all existing model/fallback behavior; no Qwen/model reduction or multimodal guard changes.
- Safe optimization affects only CortaLive model cache while idle; no system battery, swap, kernel, or global limits.
- Keep the change on `main`-based `codex/cortalive-mode`; no publisher branch changes are needed because heavy work is in the engine.
- Do not apply to the active installation.

## Review Focus

- `/proc` unavailable or malformed: telemetry degrades to unknown and queued work remains recoverable.
- Low RAM during active capture: defer rendering while capture and durable marks continue.
- Disable/restart/failure/cancel: release waiters and retain pending manual marks.
- Browser/native Settings: preserve engine selection, pairing, Zernio, and existing drawer behavior.
- Safe optimization: unload only owned model cache after heavy work finishes.

### Task 1: Resource coordinator

**Files:** create `core/resource_mode.py`; test `tests/test_resource_mode.py`.

- [x] Test memory parsing, hysteresis, opt-in defaults, safe-setting persistence/rollback, process-tree-only RSS/PSS aggregation, and synthetic before/after snapshots.
- [x] Implement bounded state/config APIs and a cancellable wait gate with backoff; read only aggregate system memory and engine descendants.

### Task 2: Queue and engine integration

**Files:** modify `core/engine.py`, `core/render_queue_v28.py`; test queue/resource regressions.

- [x] Test serialization, low-memory defer/retry, capture independence, process restart recovery, failure and cancellation through focused tests plus existing regressions.
- [x] Integrate one heavy-work gate with existing priority queue and mark recovery; safe cache eviction only when idle.

### Task 3: API and Settings UI

**Files:** modify `core/engine.py`, `web/index.html`, `web/app.js`, `web/style.css`; tests for routes and UI contract.

- [x] Test opt-in settings, RAM/swap distinction, capture and queue status, and fallback without Shizuku.
- [x] Add a compact Settings panel with enable switch and safe optimization option; keep existing motor settings reachable.

### Task 4: Regression and synthetic resource report

- [x] Run focused regressions for low memory, restart persistence, capture activity, failure/cancellation handling and no-Shizuku fallback.
- [x] Run the existing suite and synthetic resource exercise; record local `/proc` values without claiming the aspirational 4 GB target.
