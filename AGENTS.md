# Agent Instructions

## Working method
- Read this file, the README, contribution/build instructions, and relevant source before editing. Trace the actual call path and data flow; do not infer behavior from filenames or old notes alone.
- Check the current branch, worktree status, diff, remotes, and submodules before changing anything. Preserve existing user edits and uncommitted work; never reset, clean, force-push, or overwrite it to make a task easier.
- Make small, reviewable changes. Prefer short sequential shell commands whose failures remain visible; do not use `set -e`, `exec`, or `exit` to bundle multi-step work.
- Distinguish implemented behavior from plans, guesses, and unverified device behavior.

## Plans, progress, and handoffs
- For substantial or multi-step work, keep the repository's plan, progress log, and engineering handoff current. Read them before work, update them as decisions or evidence change, and update relevant documents at the end of each work session.
- Record what changed, why, exact verification performed (commands and CI run links when available), results, remaining gaps, and next actionable steps. Do not mark work complete merely because code was written.
- Reuse the existing documentation structure. Create a new plan/progress/handoff document only when the work warrants a durable record; avoid duplicate or stale status documents.

## Verification and claims
- Before claiming success, inspect the diff and run the narrowest relevant tests, then broader build/integration checks affected by the change. Check formatting, generated outputs, and CI results where applicable.
- Add deterministic regression tests for bugs. Prefer fixtures and mocks; do not turn a test into a destructive or live-device operation.
- State exactly what passed, what failed, what was skipped, and what remains unverified. A host test, mock, or emulator result is not proof of physical-device behavior.

## Automation and upstream work
- Put repeatable, deterministic checks in CI when practical, extending existing workflows rather than adding redundant jobs.
- When a change fixes an upstream defect, inspect the current upstream implementation and contribution rules. Keep local changes separable, preserve attribution and license notices, and send a focused upstream fix or backport when useful. Do not blindly merge upstream or overwrite project-specific work.

## Project-specific guidance
GBAGate combines an ESP32-S3 GBA link adapter/Battle Chip Gate, RFU compatibility, GB-Link interoperability, and hardware-facing applets. `MANIFEST.md`, `PROJECT_STATUS.md`, and `AUDIT.md` are the primary scope/evidence records.

- Read `MANIFEST.md`, `PROJECT_STATUS.md`, `AUDIT.md`, the relevant `doc/` protocol notes, and the target source before editing. The root `AGENTS.md` governs project work; `managed_components/**/AGENTS.md` applies only within that vendored component and must be respected.
- The default host checks are `make`, `make strict`, and `make compat`. Preserve the multi-optimization and sanitizer checks and add a regression test for every verified protocol/PHY bug.
- Use `qemu_esp32` for ESP32-S3 firmware boot, peripheral, timing-model, and integration tests when its board/peripheral models cover the path. Prefer tests that execute the real firmware image over a host-only simulation for firmware-specific behavior. Use actual ESP32 and GBA hardware for analog/RF measurements, electrical levels, cable behavior, and final interoperability.
- Preserve the original GB-Link/RFU compatibility behavior while adding modes. Any mode switch, transport ownership, or shared radio resource change must be tested for transitions and exclusive access, not only steady-state behavior.
- Treat AGB-015 RF claims as measured only when backed by capture/bench evidence. Keep MC13190 carrier, modulation, Manchester rate, and packet assumptions traceable to sources and measurement logs.
- Backports in `backport/` must name the upstream project, source commit/PR, local adaptation, and test evidence. Contribute useful fixes upstream when they are not specific to this adapter.
