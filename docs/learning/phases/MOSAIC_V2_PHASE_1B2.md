# MOSAIC v2 Phase 1B-2 — guarded native exit and Orb lifecycle

Source implementation and all deterministic checks passed. Physical M4 acceptance remains open.

## 1. Problem

Backend shutdown did not reach native process exit through the frontend. The desktop proxy dropped lifecycle receipts, and supervisor cleanup followed a Tauri loop that might not return.

## 2. Necessity

A successful cleanup request needs to reach the existing native teardown path. Reply text alone is insufficient to prove checkpointing or worker cleanup. The Orb also needs to distinguish loaded brains from idle unknown telemetry.

## 3. Prerequisites

Clean `main` at `81d1ad59d5336fc102e8aa767612a6697b015d54`; existing desktop session, power endpoints, resource badge and supervised child processes. No package installation or model download.

## 4. Technologies

Tauri 2 custom command and app ACL manifest, `App::run_return`, React shared external store, typed shutdown receipt, and the approved WebGL2/Canvas renderer. The existing renderer is retained; no new Three.js scene or WebGL context is created.

## 5. Rationale

Grant one argument-free command to the native page. Require the main WebView, fixed local native URL and authenticated startup stage again inside Rust. Return from the loop so the existing supervisor cleanup actually runs.

## 6. Alternatives and trade-offs

Arbitrary process/shell IPC would expose unnecessary authority. A fixed command preserves the reviewed ownership path. A complete receipt is required; incomplete cleanup leaves MOSAIC open rather than claiming exit. Browser mode displays a manual-close notice.

## 7. Architecture and data flow

Header Quit → protected power proxy → backend shutdown → projected receipt → `finishShutdown` → `requestCleanQuit` → Tauri guard → `app.exit` → `run_return` → existing supervisor stdin close, bounded wait and reap. Desktop actions start at the existing typed receipt and do not submit a second shutdown request.

## 8. Algorithms

A receipt must confirm `sqlite_checkpointed` and `workers_reaped`, with no warnings. Duplicate pending calls share one Promise. Rust’s atomic guard accepts one authorized transition. A 60 ms one-shot delay allows a securing-state notice without relying on requestAnimationFrame, which can pause in hidden windows.

## 9. Chronological implementation

Inspected installed Tauri loop/ACL source, current supervisor cleanup and backend action receipts. Added the returning loop and fixed command with narrow capability metadata; preserved typed receipt projection; added header/desktop bridges; shared existing telemetry with the Orb; added synthetic tests. Initial TypeScript, 178 frontend tests and Rust compilation passed. No app was launched.

## 10. Important code

- [`request_clean_quit`, `CleanQuitGuard`](../../../src-tauri/src/main.rs): argument-free IPC and one-shot authorization.
- [Build manifest](../../../src-tauri/build.rs) and [capabilities](../../../src-tauri/tauri.conf.json): only the quit command is granted to the native view.
- [`requestCleanQuit`](../../../frontend/particle-preview/lib/native-lifecycle.ts): fixed bridge and safe fallback.
- [`finishShutdown`](../../../frontend/particle-preview/lib/power/shutdown.ts): complete receipt gate and duplicate suppression.
- [`shutdownReceipt`](../../../frontend/particle-preview/lib/power/receipt.ts): strict projection.
- [`BrainStatus`](../../../frontend/particle-preview/components/brain-status.tsx): explicit Quit and shared telemetry producer.
- [`brainVisualState`](../../../frontend/particle-preview/lib/orb/brain-lifecycle.ts): lifecycle mapping.
- [`PinkParticlePresence`](../../../frontend/particle-preview/components/pink-particle-presence.tsx) and [engine](../../../frontend/particle-preview/lib/orb/orb-engine.ts): update mode on the existing renderer.

## 11. Communication

The browser supplies only the closed shutdown operation. Tokens remain on the server. The native command takes no model text, process IDs, paths or arguments. Local capability scopes include only the two pre-existing localhost native URLs and the main WebView. Desktop receipt projection excludes unrelated fields.

## 12. Commands

From repository root: `pnpm --dir frontend/particle-preview build`, frontend `typecheck` and `test:integration`, backend non-integration pytest and contract `--check`. Run `cargo check` and `cargo test` in `src-tauri/`. Build refreshes ignored `.next/BUILD_ID`. These commands do not launch native MOSAIC or prove physical teardown.

## 13. Errors and solutions

`Builder::run` did not guarantee post-loop cleanup; installed Tauri source documents `run_return` for that purpose. Typed lifecycle fields were discarded by the action proxy and are now projected. Malformed or incomplete receipts cannot invoke quit. Failed/missing native IPC displays a safe manual-close notice. These are source findings; no physical failure reproduction is claimed.

## 14. Performance experiments

No new performance, residual-process, RAM or inference benchmark. Existing 10-second badge polling is reused. Orb state changes update amplitude/speed targets on one existing engine. No additional WebGL context, polling interval or animation loop is added.

## 15. Security

Existing same-origin/HttpOnly desktop authorization protects server calls. The new Tauri ACL permits only `request_clean_quit`; Rust checks caller identity, URL and startup stage. No generic shell or process IPC is exposed. Tests use synthetic receipts and fake bridges. Model eviction releases owned model memory; it is not evidence that all host RAM or unrelated local services vanish.

## 16. Tests

Focused frontend run: 178 passed, zero failures. New cases cover complete/incomplete/malformed receipts, single bridge invocation, duplicate suppression, browser fallback, failed IPC, no duplicate server shutdown, proxy projection, exact shutdown alias and all five Orb lifecycle states. Existing halo/mask-cadence cases remain in the full frontend run. Final matrix: backend 956 passed/2 deselected, contract 1.0.3 verified 130 paths/170 operations, production frontend build and TypeScript passed, 178 frontend tests passed, Rust check and 11 tests passed; zero failures.

## 17. Git evidence

Baseline `81d1ad5`, clean `main`. Implementation commit: `f8a2e7c` (`feat(native): wire Tauri clean zero-RAM quit hook and Orb lifecycle states`), followed by the decisions/learning closeout commit. Push is gated on all final deterministic suites passing. No completion tag while physical acceptance remains pending.

## 18. Limitations

The native app was not launched. Physical M4 shutdown, residual processes, actual model eviction and live visual behavior remain unverified. The existing debug supervisor ownership model remains; release packaging is still a later phase. SQLCipher Keychain and owner migration acceptance remain open from Phase 1A-3.

## 19. Rebuilding exercises

Feed an incomplete fake receipt to `finishShutdown` and prove no command is invoked. Feed two simultaneous valid receipts and prove one IPC call. Deny native authority in the Rust guard and verify it stays unrequested. Map unknown telemetry and confirm it never becomes unloaded zero model RAM.

## 20. Education and provenance

Teach typed receipts, command allowlists, returning event loops and one shared telemetry store with synthetic data. Distinguish verified automated behavior from source-supported design and pending physical M4 acceptance. Do not publish credentials, cookies, owner conversations or invented RAM measurements.
