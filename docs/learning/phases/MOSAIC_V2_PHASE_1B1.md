# MOSAIC v2 Phase 1B-1 — daily views and live brain status

Implementation and deterministic verification passed. Native visual and live power acceptance remain open.

## 1. Problem

Many separate navigation items made daily workflows hard to scan. The shell also lacked direct Slot A/B status and access to existing power lifecycle routes.

## 2. Necessity

Five daily views group related actions while retaining the existing backend wiring. Resource state helps users distinguish a pinned fast brain, idle heavy slot and unavailable telemetry.

## 3. Prerequisites

Baseline `a7cc53151b978149e2f7aa45ce4fd15495db91c9`, clean `main`, existing slot telemetry, `/power/*` routes and native HttpOnly desktop session verification. No dependency installation was needed.

## 4. Technologies

Next.js route handlers hold backend credentials. React hooks manage polling and cleanup. TypeScript validates domain shapes, and Node’s test runner exercises the dispatcher with fake upstream responses.

## 5. Selection rationale

Keep workspace IDs and renderers stable. Change the navigation metadata and add secondary buttons so existing Chat, Notes, Capture and other flows remain available.

## 6. Alternatives and trade-offs

A generic proxy would accept more inputs than this task needs. The chosen dispatcher maps four literal operations to fixed paths. Periodic polling is simple but not instantaneous; it runs every ten seconds after success and pauses after errors until a user refresh or visibility/session change.

## 7. Architecture and data flow

The dashboard reads `dailyViews` and `viewFor`. Secondary tabs call the existing `selectSection`. `BrainStatus` posts an operation to `/api/power/operation`; the route checks origin/host, the native cookie and typed inputs, then adds the bearer credential to a server-side fetch. Only projected telemetry or receipts return.

## 8. Algorithms

The dispatcher uses a closed operation map and strict per-operation boolean options. Response bodies are bounded at 256 KiB. Slot decoders validate model strings, states, pressure enum and nonnegative integer RAM. Warning and critical pressure generate a visible banner. Unknown residency never becomes idle zero RAM.

## 9. Chronological implementation

Verified the baseline, inspected connection/action/session helpers and backend schemas, added daily view metadata, preserved renderers, built the closed proxy, then implemented abortable polling and tests. A first TypeScript pass and 169 frontend tests succeeded. Final verification passed; results are recorded below.

## 10. Important code

- [`dailyViews`, `viewFor`](../../../frontend/particle-preview/lib/workspace/navigation.ts): canonical grouping.
- [`MosaicDashboard`](../../../frontend/particle-preview/components/mosaic-dashboard.tsx): primary and secondary navigation.
- [`handle`](../../../frontend/particle-preview/app/api/power/operation/route.ts): closed server dispatcher.
- [`BrainStatus`](../../../frontend/particle-preview/components/brain-status.tsx): polling, explicit buttons and cleanup.
- [`decodeSlots`, `badgeLabels`, `pressureMessage`](../../../frontend/particle-preview/lib/power/status.ts): typed telemetry and presentation rules.
- [Tests](../../../frontend/particle-preview/tests/power-workspace.test.mjs): synthetic request and response checks.

## 11. Communication

Browser requests carry only an operation and optional typed boolean. `resources` maps to GET `/health/resources`; boot, sleep and shutdown use POST `/power/*`. No caller URL or token is accepted. The UI exposes only Boot and Sleep; shutdown returns a receipt to authorized callers without adding process-exit behavior.

## 12. Commands

From repository root: `pnpm --dir frontend/particle-preview build`, then `typecheck` and `test:integration`. Full checks use `backend/.venv/bin/python -m pytest -q -c backend/pyproject.toml -m 'not integration'`, contract `--check`, and `cargo check` plus `cargo test` in `src-tauri/`. Build refreshes ignored `.next/BUILD_ID` for native asset verification.

## 13. Errors and solutions

The proxy returns sanitized configuration, forbidden, desktop_locked, invalid_body, invalid_request, permission_denied, resource_deferred, protocol, cancelled_or_timeout and power_unavailable categories. Raw error bodies and exceptions are not returned. Failed polling clears stale telemetry and stops repeated fetches. No native failure was reproduced during this implementation.

## 14. Performance experiments

No performance experiment was run. Ten-second polling is a configured interval, not a measured latency or CPU result. Estimated RAM is relayed from the backend and labeled as an estimate.

## 15. Security

The existing HttpOnly desktop cookie verifier gates every operation. Same-origin/host headers and the existing client marker are required; browser Authorization headers are rejected. Fetch paths are fixed, redirects are refused, response size and time are bounded, and response projection drops unknown fields. Credentials are never placed in browser code, rendered text or test output. All credentials used in tests are synthetic.

## 16. Testing

Initial frontend suite: 169 passed, zero failures. Cases cover grouping/completeness, origin and cookie enforcement, fixture/expired sessions, unknown operations/fields, payload forwarding, sanitized failures, response projection, pinned/idle/unknown state and pressure banners. Final run: backend 956 passed/2 deselected (zero failures), contract 1.0.3 verified 130 paths/170 operations, frontend production build and TypeScript passed, 171 Node tests passed, Rust check and 10 tests passed. No deterministic check failed in the final run.

## 17. Git evidence

Starting commit: `a7cc53151b978149e2f7aa45ce4fd15495db91c9`. Worktree initially clean. Navigation commit: `2849ac5` (`feat(ui): consolidate desktop navigation into 5 core daily views`). The second commit uses `feat(ui): add secure power/resources proxy and live Slot A/B RAM status badge`; publication is gated on the passing deterministic checks above. No completion tag is claimed while manual acceptance is pending.

## 18. Limitations

No native desktop was launched, no inference was initiated and no owner content was accessed. Native layout, keyboard usability and real power button behavior await owner verification. Rust process exit and Orb lifecycle animation remain Phase 1B-2 work. Shutdown is not a desktop quit action in this slice.

## 19. Rebuilding exercises

Add a synthetic workspace grouping in a disposable exercise and verify every existing ID appears once. Feed an unknown slot and confirm it is not labeled idle. Send an unknown operation or caller URL to the fake proxy and prove no upstream fetch occurs. Simulate a denied cookie and a backend error containing a fake token and verify the browser receives neither the token nor the body.

## 20. Educational content and provenance

Use synthetic slots to explain pinning, heavy-slot idleness and pressure protection. Show the route’s fixed mapping and projected receipts. Source and automated tests are current verified evidence; native acceptance and physical RAM/latency results are unmeasured. Do not publish keys, cookies, personal records or invented benchmark claims.

Phase 1B-1 build correction: a polling cancellation edit accidentally duplicated a `const` declaration in the action handler. The production build rejected the syntax; the handler declaration was corrected before the final verification run. This was a source edit failure, not a native runtime failure.
