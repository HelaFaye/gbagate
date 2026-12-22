# AGENTS.md

These shared rules apply throughout this repository. More-specific nested AGENTS.md files add or specialize rules for their subtree. Follow the repository's CONTRIBUTING, security, build, and test documentation too.

## 1. Understand the actual repository state
- Read this file, README, relevant architecture/design docs, contribution/build/test instructions, and the source involved. Trace call paths, data flow, ownership, and external contracts before editing.
- Inspect active branch, tracking/upstream refs, recent commits, status, staged/unstaged diffs, untracked/generated files, remotes, and submodules. Do not assume the default branch is active.
- Preserve user/other contributors' work. Never reset, clean, force-checkout, force-push, or overwrite changes for convenience. Fetching is not permission to merge or rebase.
- Verify actual source revisions, dependency pins, target architecture, board/device/game revision, and runtime configuration. Treat old notes, names, summaries, and third-party claims as leads, not proof.

## 2. Make small, evidence-led changes
- Prefer the smallest fix for a demonstrated problem. Follow existing architecture, APIs, naming, formatting, resource, timing, and compatibility constraints; avoid speculative abstractions and unrelated cleanup.
- Do not invent measurements, pinouts, register meanings, protocol behavior, supported versions, or performance results. Label facts, measurements, derived values, estimates, hypotheses, and plans distinctly.
- Before changing APIs, wire/file formats, binary layouts, persistent data, or cross-repository contracts, identify consumers and compatibility/migration consequences.
- Add focused regression coverage for confirmed bugs. Keep unrelated refactors separate.

## 3. Plans, progress, and handoffs
- For substantial work, read the existing plan, progress/status log, decisions, and handoff first. Continue the existing record; do not create competing documents.
- Update plans when scope, priority, dependencies, or sequence change. Update progress as evidence arrives. At the end of each work session/turn that advances the project, update the relevant progress and handoff.
- Record date, changes/rationale, exact files/commits, commands and CI run links, observed results, unresolved questions, and what remains unverified.
- A handoff must work without chat history: branch/ref and commit, worktree caveats, authoritative docs, verified facts, failed/blocked checks, artifacts/logs, risks, and ordered next steps.
- Do not create tracking docs for trivial edits. Keep README, roadmap, issues, plan, progress, and handoff status consistent.

## 4. Verify the actual target
- Identify target architecture, OS, toolchain, SDK/framework, board/device revision, runtime, and configuration. Run narrow tests first, then broader affected build/integration checks.
- Inspect output and exit status. Run applicable format, lint, static analysis, sanitizer, unit/integration, packaging, generated-file, and diff/whitespace checks.
- Use the most accurate emulator for the actual target/peripherals; prioritize fidelity over raw speed, then optimize runtime. Prefer running the real target firmware/software image over host-only approximations when supported.
- For ESP32 firmware, use qemu_esp32 for ESP32-S3/C5 checks when its SoC/board/peripheral models cover the path. Preserve chip differences; one variant's model does not prove another.
- For GBA behavior, use mGBA or another validated GBA emulator. SkAIEmu is an optional single-console accuracy cross-check only: its currently pinned GBA `gba_tick_sio()` is a stub and does not provide a multiplayer cable bus. Keep mGBA as the validated multi-core link/cable backend until another emulator's serial bus and multi-instance synchronization are independently validated. All modifications to mGBA emulator/library source (including GBA SIO, timing, scheduler and core behavior) belong in `HelaFaye/mgbAI`; GBAGate owns only the test harnesses, shims, adapters and CI integration. See `doc/MMO.md`, “mGBA source and patch ownership” and “Independent GBA accuracy cross-check”. For other non-x86 targets, select an emulator that models that actual architecture/peripherals.
- The `make mgba-shim` target defaults to the system `-lmgba` for local convenience and accepts `MGBA_CPPFLAGS`, `MGBA_LDFLAGS` and `MGBA_LIBS` overrides. CI builds and installs the shared library, headers and generated `mgba/flags.h` from the exact pinned `HelaFaye/mgbAI` source tree used for `mgba-headless`, then links both ctypes shims against that install and verifies the resolved library path with `ldd`. The mGBA Release C/C++ flags intentionally omit `-DNDEBUG` so internal structure layouts match the native shims. Do not attribute local shim results to mgbAI unless the same source revision, generated headers, library and ABI are verified. Every C translation unit that dereferences `struct mCore` must include `<mgba/flags.h>` before any other `<mgba/...>` header, because generated feature macros such as `ENABLE_DEBUGGERS`, `ENABLE_VFS`, `ENABLE_DIRECTORIES` and `MINIMAL_CORE` change that structure's layout. The pinned Linux mgbAI build also currently compiles `libmgba` with `-DENABLE_DIRECTORIES` via `FEATURE_DEFINES` while `flags.h.in` omits it because the CMake variable is unset. CI must mirror `-DENABLE_DIRECTORIES` in `MGBA_CPPFLAGS` for both shims and verify the library's Ninja build contains the same define.
- A host build, x86 CI, mock, simulator, emulator, static analysis, or ERC/DRC pass proves only what that method covers. Use physical hardware for electrical, analog, RF, thermal, acoustic, mechanical, sensor, or timing claims not faithfully modeled.
- Report exactly what passed, failed, was skipped, and remains unverified. Compilation alone does not prove runtime, compatibility, safety, or performance.

## 5. Integrate CI into existing workflows
- Before adding a workflow, inspect .github/workflows, triggers, jobs, matrices, permissions, and reusable workflows.
- When an existing workflow has the right trigger and purpose, add the check as a step, job, matrix entry, or reusable-workflow call. Do not duplicate triggers or repeat setup/build/test work in a separate workflow.
- Add a separate workflow only for a genuinely distinct trigger, permission boundary, schedule, runtime/isolation need, or lifecycle that materially benefits from separation; document why.
- Add deterministic regression tests and CI for reproducible defects. Use fixtures/mocks for external services/hardware; routine CI must not depend on live endpoints or destructive device operations. Keep verbose generated builds in retained log artifacts with concise console tails so they cannot eclipse later diagnostic output; for `continue-on-error` steps, record the actual step `outcome`, not only the successful job-step `conclusion`.
- Integration tests that spawn services must await child-process exit before the next case; fixed sleeps are not a reliable port-release barrier. Prefer loopback ephemeral ports over fixed ports, and do not lower the runner's privileged-port threshold merely to bind a test server.
- For non-x86 targets, use an appropriate emulator, cross-toolchain, container, or correctly configured self-hosted runner. Keep hardware and long performance runs separate from fast regression gates.
- Verify the workflow on the actual PR/branch head and inspect logs/artifacts. A workflow file or queued job is not a passing test.

## 6. Review upstream and dependencies regularly
Applies to forks and to copied/vendored code, submodules, patches, generated code, and material dependencies.
- At least monthly while an integration is active, and before releases/major integration work, check authoritative upstream commits, supported branches, tags/releases, changelogs, compatibility notes, security advisories, and fixes for known local issues.
- When touching an upstream-derived component, check again; compare the exact local pin/vendor/submodule revision with the relevant upstream revision. Verify the real source repository and fork parent.
- Record date, upstream repository and exact refs/versions inspected, relevant changes, and whether adopted/deferred/rejected with reason. Use existing dependency/plan/progress/handoff docs; add a tracker only when useful.
- Do not blindly merge or update to latest. Preserve local adaptations and patch provenance; review diffs and API/ABI changes; adopt focused, reversible updates. Explain intentional pins and unvalidated newer versions.
- After updates, run relevant upstream tests and this repository's integration/regression checks. Recheck licensing, attribution, and security.
- Contribute generally useful fixes to the owning upstream project when appropriate. Record issues/PRs/commits and local backports; avoid unexplained private divergence.

## 7. Provenance, safety, terminal and Git discipline
- Retain provenance for technical claims: source/path/commit, datasheet revision/page, firmware/model hash, tool version, setup, reproducible command, units, and uncertainty.
- Separate raw observations from interpretation. Preserve negative results and contradictions; resolve or label them unresolved.
- Do not commit credentials, private keys, proprietary firmware/BIOS, copyrighted ROMs/assets, private device data, or excluded generated files. Prefer synthetic fixtures and documented local inputs.
- Default physical/destructive operations to read-only/simulation. Require explicit authorization for flashing, writes, calibration, high-current or irreversible actions; record target, operation, safe state, and recovery path.
- Prefer short sequential terminal commands with visible output. Avoid opaque multi-step shell chains; do not use `set -e`, `exec`, or `exit` to conceal/bundle failures. Verify command paths, capitalization, options, branch names, and tool versions. Never force-push shared history.
- Review the final diff, status, generated files, and test results before reporting.

## 8. Keep AGENTS.md current as the project evolves
- Treat this file as a living set of operational instructions, not a one-time policy snapshot. When work reveals a durable project-specific rule, corrected path or command, new build/test entry point, changed dependency/upstream relationship, emulator limitation, hardware constraint, recurring failure, security boundary, or useful workflow preference, assess whether AGENTS.md should be updated.
- Update the narrowest applicable AGENTS.md in the same workstream/session once the change is verified. Put subtree-specific rules in the relevant nested file; put repository-wide rules at the root. Do not duplicate a rule across files when inheritance already covers it.
- Keep instructions evidence-based and actionable. Prefer a concise rule and a pointer to the authoritative design/procedure document over copying large explanations or volatile status into AGENTS.md.
- Remove or revise obsolete, contradicted, overly broad, or disproven instructions when new evidence supersedes them. Check the rest of the file and relevant nested guidance for conflicts before editing.
- Do not add one-off task notes, guesses, personal commentary, or temporary debugging steps. Record transient findings in progress/handoff docs instead.
- Verify referenced files, commands, workflow names, branch names, and dependency versions against the current tree before recording them. At the end of substantial work, include any AGENTS.md maintenance in the diff review and handoff/progress note.

## Project-specific rules

GBAGate combines an ESP32-S3 GBA link adapter/Battle Chip Gate, RFU compatibility, GB-Link interoperability, and hardware-facing applets. `MANIFEST.md`, `PROJECT_STATUS.md`, and `AUDIT.md` are the primary scope/evidence records.

- Read `MANIFEST.md`, `PROJECT_STATUS.md`, `AUDIT.md`, the relevant `doc/` protocol notes, and the target source before editing. The root `AGENTS.md` governs project work; `managed_components/**/AGENTS.md` applies only within that vendored component and must be respected.
- The default host checks are `make`, `make strict`, and `make compat`. Preserve the multi-optimization and sanitizer checks and add a regression test for every verified protocol/PHY bug.
- Use `qemu_esp32` for ESP32-S3 firmware boot, peripheral, timing-model, and integration tests when its board/peripheral models cover the path. Prefer tests that execute the real firmware image over a host-only simulation for firmware-specific behavior. Use actual ESP32 and GBA hardware for analog/RF measurements, electrical levels, cable behavior, and final interoperability.
- Preserve the original GB-Link/RFU compatibility behavior while adding modes. Any mode switch, transport ownership, or shared radio resource change must be tested for transitions and exclusive access, not only steady-state behavior.
- Treat AGB-015 RF claims as measured only when backed by capture/bench evidence. Keep MC13190 carrier, modulation, Manchester rate, and packet assumptions traceable to sources and measurement logs.
- Backports in `backport/` must name the upstream project, source commit/PR, local adaptation, and test evidence. Contribute useful fixes upstream when they are not specific to this adapter. Code taken in from another project (e.g. `rom/novaboot/handoff.S` from gen3-poke-multiplayer) names its source repository, commit and file, and what was changed, in its header.
- Mutation checks are kept as specs: `test/mutants/*.json`, run with `python3 tools/mutants.py <spec>` (each mutant applied, the command run, the file restored). Add or extend a spec with each new test.
- The hybrid carrier-touch firmware the Emerald-through-the-board tests run on qemu_esp32: `tools/build_hybrid.sh [build dir]`; a test runs another build with `GBAGATE_HYBRID_FLASH=<dir>/flash-qemu.bin`.
- `GBAGATE_MODEL_GBA_TEST=1` is only for the two-adapter QEMU MMO harness, whose model GBA connects over UART1; it bypasses the board's physical multiboot SPI transfer. It requires `GBAGATE_UART_BRIDGE=1`, is asserted by the harness log check, and must remain off in ordinary hardware/release images.
- Emerald tests needing a save to continue from use `test/mgba/emerald_save.py` (made by the game from the ROM, cached in the build directory, never committed). CI builds the ROM from the pinned public `HelaFaye/pokeemerald` decompilation and verifies `rom.sha1`; it must keep the generated ROM and save on the ephemeral runner and must not upload either as an Actions artifact or commit them. `make mgba-novaboot-native` boots the resident payload on each mGBA core; it requires the user's own ROM, `make -C rom/novaboot`, and a hybrid QEMU image built by `tools/build_hybrid.sh`, which enables the model-GBA test flag by default. NovaBoot's payload owns EWRAM `0x0203D000-0x0203FE00`; its one-shot handoff is `0x0203FE00-0x02040000` (`rom/novaboot/nb_layout.h`). The linker includes the resident payload's mutable data/BSS in the copied image; keep resident state there and within the payload limit. `emerald.FREE_EWRAM` (`0x0203F000`) is inside the payload and must not be used for runtime scratch. NovaBoot mGBA tests use the handoff region only for one-shot injected helpers (`cable_trade.py`'s go there through its `CODE_BASE`/`OUT`, as `novaboot_cable_club.py` sets them). `test/mgba/emerald.py` assembles injected Thumb helpers with `clang --target=arm-none-eabi`, links them with `ld.lld`, and extracts symbols/binaries with `llvm-nm` and `llvm-objcopy`; emulator CI must install the `clang`, `lld` and `llvm` packages in addition to `gcc-arm-none-eabi` and check all four commands.
- The hardware NovaBoot mode reads `novaboot/novaboot.mb` from the active storage volume and borrows the logo from a valid user-owned root-level `.gba` or `.mb` program. Keep this runtime staging path separate from QEMU, which installs the emulated GBA state directly; never commit a copyrighted ROM or logo.
- The hardware MMO transport uses the optional `mmo` raw-WebSocket URL in `wifi.txt`/setup, separate from Celio's Socket.IO URL. It sends MMO v1 SLIP frames as WebSocket binary payloads; no production server or application-level authentication is bundled. Never invent an endpoint or describe the test UART server as production service. `qemu/mmo_ws_server.py` is a stdlib-only development gateway that wraps the TCP test server; it binds to loopback by default and must not be exposed as a production or authenticated service. Its binary-frame/handshake tests are part of `make`.

- Treat `HelaFaye/SkAIEmu` as the maintained emulator fork (renamed from `HelaFaye/SkyEmu`). Before changing or updating it, inspect its current root `AGENTS.md`, README, upstream provenance and exact source revision. Keep GBAGate-side CI harnesses/adapters in this repository and record the exact SkAIEmu revision consumed by CI. Its smoke remains a non-blocking single-console diagnostic; when `continue-on-error` is used, report the step `outcome`, not only its `conclusion`. Apply this to the optional Emerald wired-battle diagnostic as well.

- Treat `HelaFaye/mgbAI` as the canonical working fork for all mGBA source patches. It is a fork of `mgba-emu/mgba`; retain upstream commit provenance and follow its `CONTRIBUTING.md` for coding style and component/commit naming. The root tree had no `AGENTS.md` at the inspected revision. Keep GBAGate-only test harness changes here, and update the pinned mgbAI commit in `.github/workflows/ci.yml` only after the relevant build and regression evidence is reviewed. GBAGate's native shims must follow the pinned revision's `GBA_REG_*` / `GBA_SIO_*` names, two-argument `GBASIOSetDriver`, `GBASIODriver` callbacks, `mColor` framebuffer type and by-value `mCore->writeRegister` API.

## Upstream/dependency scope

Review ESP-IDF, managed components (respect nested AGENTS.md), GB-Link adapter firmware, and qemu_esp32 separately. Check component-manager pins and local modifications before updates.


## Branch-specific work focus: GB-Link 2.2.7 / RFU / AGB-015 investigation

This branch adds Battle Chip Gate and GB-Link adapter behavior, RFU/AGB-015 radio investigation, save tooling, and exclusive radio-mode ownership while retaining the existing GB-Link compatibility path.

- Read `MANIFEST.md`, `PROJECT_STATUS.md`, `AUDIT.md`, `doc/RFU-RF.md`, `doc/RADIO-MODE-SWITCHING.md`, `doc/SECURITY.md`, and the relevant tests before changing this workstream.
- The status record says GB-Link firmware 3.0 integration is not yet on this branch. Do not describe this branch as 3.0-compatible merely because a sibling firmware branch or server supports 3.0. Keep the checked-in adapter version, USB identity, command/mode IDs, and client compatibility evidence explicit.
- Preserve the distinction between the existing GBA-facing RFU command engine, the current ESP-NOW peer transport, and the experimental OEM AGB-015 RF implementation. The RF document explicitly does not claim OEM interoperability. Do not infer packet framing, frequency hopping, TDMA, CRC, retransmission, RF range, or carrier behavior without original-adapter captures or independent source evidence.
- Enforce exclusive ownership of the ESP32-S3 radio across ONLINE, WIRELESS, SDR_RX, OFF, and FAULT states. A failed stop/cleanup is a hard barrier; do not start another owner while radio state is uncertain. Test partial startup, failed teardown, restoration, and reset/recovery paths.
- Save-tool and firmware-update code must validate inputs, isolate secrets and user save data, and never rewrite source saves in tests. Use synthetic fixtures and authorized devices only.
- Keep RF timing, analog levels, USB, and final GBA/AGB-015 interoperability as hardware evidence, not QEMU/host-test claims. Integrate deterministic host checks into the existing `.github/workflows/ci.yml`.

- qemu/gblink_mmo_proto.py is the GB-Link GBA MMO protobuf presence translator; qemu/gblink_mmo_gateway.py is its loopback/development WebSocket proxy. The gateway must forward GB-Link login/create control messages to the original server and enable presence only after an upstream login success. Never synthesize account authentication or send account tokens to the MMO v1 service. Preserve all original game fields except reserved synthetic-avatar interaction IDs; cross-game maps require explicit verified bindings.
