# MOSAIC v2 Decisions Log

These are owner-locked target decisions for MOSAIC v2. They define intended
architecture and constraints; they do not claim the components are implemented,
installed, measured, or deployed. Changes to these decisions require an explicit
architecture review.

## Hardware and local AI

- Target hardware: 24 GB M4 MacBook Air and Samsung S24.
- AI inference is 100% local, with no paid cloud LLMs.
- Target Ollama model stack, estimated at about 10.8 GB on disk:
  - Slot A, pinned: `qwen3:1.7b`.
  - Slot B primary for vision, tools, and thinking: `qwen3.5:9b`, 64K context,
    `q8_0`.
  - Slot B multilingual RAG: `qwen3-embedding:0.6b`.
  - Slot B OCR: `mosaic-glm-ocr:native-bf16-10-9-3`.
- Disk use, memory fit, and model quality remain to be measured on target hardware.

## Voice and audio

- Use an embedded Swift sidecar named `mosaic-audio-helper` with FluidAudio ANE,
  `sherpa-onnx`, Apple Vision OCR, and `VoiceProcessingIO` acoustic echo
  cancellation.
- Do not use Electron, `whisper.cpp`, or a separate OpenWhispr app.
- Kokoro-82M `af_bella` is the only TTS voice. There is no Apple TTS fallback.

## Agent and computer control

- Lazy-spawn standalone NOCA controllers on `:8000`, `:8001`, and `:8002`; the
  target idle memory use is 0 MB.
- Freefall follows a Plan → Act → Verify loop as a separate local service. Route
  it through MOSAIC stdio MCP and `ToolExecutor` one-use approvals.

## Mobile sync

- Use a hosted Next.js PWA for Samsung S24 on Cloudflare Pages, with 30-second
  chunked IndexedDB storage and Screen Wake Lock.
- Use Supabase Free Tier in Mumbai for an auto-purge relay. Purge after Mac-side
  SHA-256 verification.
- This remote relay is a planned data path and needs security and privacy review
  before implementation.

## Packaging and engineering

- Package a standalone `MOSAIC.app` using Next.js `output: 'standalone'`, bundled
  Node, and the Swift sidecar.
- Sign with a free persistent Keychain certificate named `MOSAIC Local Signer`.
- Deliver Phases 0–8 as full-stack vertical slices: Backend + OpenAPI Contract +
  Frontend/Tauri together in each phase. Enable SQLCipher in Phase 1.

## Recovery compatibility

Reviewed conversation imports explicitly support database schemas 6 through 10.
Schema 10 adds `personal_calendar_events` and its index without changing
conversation data. Unknown future schemas remain rejected by
[`conversation_plan`](../scripts/native/recovery.py).
