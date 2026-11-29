# Implementation plan: temporal layouts and approved titles

## Files

- `core/layout_v3.py`: temporal mode schedule and one-pass segmented filter graph; title overlay sizing.
- `core/engine.py`: classify temporal windows, build the schedule, and pass it with the selected title to rendering.
- `publisher_local/`: explicit local draft derivation keyed by digest and approved title, with no queue or network path.
- `tests/test_layout_v3.py`, `tests/test_camera_single.py`, and a focused publisher-local test: real media fixture transitions, title fit, and draft safety.

## Tasks (test first for each behavior)

1. Add a generated short-video fixture with an actual single/reaction visual transition; demonstrate current composition misses the transition, then implement the hysteretic schedule and segmented graph while retaining the source base.
2. Add tests for short and long title composition; implement centered ASS title events and width-based font fitting in the existing render path.
3. Add a local derivation test that binds output to the original digest and approved title while leaving publication state unchanged; implement a local draft-only derivation API with no analysis or publisher enqueue call.
4. Run the focused regressions and the existing relevant test suites; inspect the final diff for scope, secrets, authorization changes, and partial-publish paths.

The implementation runs in the independent `codex/official-platform-icons` clone at `0ae77ea`. A backup of the four original files is at `/data/data/com.termux/files/home/.cortalive-repo-sync/.local-backups/task93-pre-edit-20261128-232728-27150`.
