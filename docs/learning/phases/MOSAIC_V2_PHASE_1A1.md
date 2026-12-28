# MOSAIC v2 Phase 1A-1 — model stack and memory slots

Evidence labels: source changes and deterministic checks are verified in this
checkout; configured model sizes are estimates, not measurements.

1. **Problem.** Defaults and admission rules did not describe the locked four-model stack.
2. **Necessity.** Heavy inference, embeddings, and OCR need one shared residency limit.
3. **Prerequisites.** Clean `main` at the Phase 0 public baseline and local test dependencies.
4. **Technologies.** Python dataclasses, asyncio locks, Ollama HTTP, FastAPI and OpenAPI.
5. **Selection rationale.** A distinct Slot B mutex gives one explicit heavy residency owner.
6. **Alternatives/trade-offs.** Per-model idle timers are simpler; explicit eviction makes switching predictable.
7. **Architecture/data flow.** `Settings.from_env` selects models; `ResourceManager.model` admits and serializes Slot B; health exposes a bounded snapshot.
8. **Algorithm.** Admission refreshes `/api/ps`, evicts another Slot B model with `keep_alive: 0`, then reserves memory and dispatches.
9. **Chronology.** Set defaults and estimates, add the mutex, pressure eviction, telemetry, and deterministic tests.
10. **Important code.** [`Settings.from_env`](../../../backend/app/core/config.py), [`ResourceManager`](../../../backend/app/resources.py), [`CancellableMutex`](../../../backend/app/models/scheduling.py), and [`OllamaClient.unload_model`](../../../backend/app/models/ollama_client.py).
11. **Communication.** `/health/resources` is authenticated; `slots` has `slot_a` (`model`, `state`, `resident`, `pinned`), `slot_b` (`model`, `state`, `resident`, allowed `models`), `memory_pressure`, and `estimated_mosaic_ram_bytes`.
12. **Commands.** Run Python checks from the repository root with `backend/.venv/bin/python`.
13. **Errors/root causes/solutions.** Legacy 3072 MiB estimates were updated to 2048 MiB for `qwen3:1.7b`.
14. **Measurements.** RAM figures are configured estimates; no model load or hardware benchmark was run.
15. **Security.** No model downloads, prompts or screen data are included; resource telemetry requires the local token.
16. **Testing.** Verified: backend 929 passed/2 deselected; contract 1.0.3 with 127 paths/167 operations; TypeScript passed; frontend 162 passed; Rust check passed and 10 Rust tests passed. Two backend deprecation warnings were reported.
17. **Git evidence.** Work is based on the verified Phase 0 `main` commit; commit hashes are recorded after the acceptance suite passes.
18. **Limitations.** Lifecycle actions and SQLCipher are separate Phase 1A slices.
19. **Rebuilding exercise.** Use a fake Ollama residency list to switch embedding → primary → OCR and assert explicit unload order.
20. **Educational content.** Explain why a mutex and a memory estimate solve different parts of model residency control.
