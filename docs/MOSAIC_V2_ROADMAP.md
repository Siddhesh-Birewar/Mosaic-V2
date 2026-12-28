# MOSAIC v2 Roadmap

The roadmap is locked as full-stack vertical slices. Every phase includes the
backend, OpenAPI contract, and frontend/Tauri work required for its feature.
Targets in this table are plans, not claims of completed implementation.

| Phase | Vertical slice | Exit gate |
|---|---|---|
| 0 | Trunk, Schema-10 recovery, signing certificate, and specification anchor | Clean public `main` baseline; schema-10 import accepted while unknown future schemas are refused; privacy scan and deterministic checks pass; signing identity setup status recorded |
| 1 | Qwen 3.5, two-slot RAM governor, SQLCipher, and five-view shell | Slot lifecycle and resource limits verified; SQLCipher storage and migration checks pass; five views work through the contract |
| 2 | Swift `mosaic-audio-helper` and Capture UI | Sidecar lifecycle, local capture path, permission denial, and cancellation are covered |
| 3 | Kokoro Bella, AEC, voice approvals, and Chat UI | Bella output and AEC are verified on device; voice actions require visible approval |
| 4 | Lazy NOCA and Freefall, screen/PDF reader, Agent UI, and Knowledge UI | Lazy startup and shutdown are verified; Freefall actions pass through typed MCP and one-use approvals; screen data handling is reviewed |
| 5 | Google/Apple MCP and Agenda UI | Provider access is opt-in, scoped, and approval-gated; calendar operations are verified |
| 6 | Samsung S24 PWA and Supabase auto-purge relay | Chunk resume, hash verification, expiry/purge, and mobile privacy behavior pass end-to-end checks |
| 7 | Security, retention, and chaos testing | Threat cases, retention rules, recovery, and injected failure behavior pass documented checks |
| 8 | Standalone signed `MOSAIC.app`, Cloudflare Pages, and production deployment | Reproducible package and signing are verified; production deployment and rollback are documented |

Architecture constraints and selected components are recorded in
[`DECISIONS_LOG.md`](DECISIONS_LOG.md). Exit gates must be evidenced before a
phase is treated as complete; planning text is not acceptance evidence.
