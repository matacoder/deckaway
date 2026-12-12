# Local model: Qwen4-35B-A3B 256K on Windows (Basalt)

Source: matacoder/3090-ai-recepts @ 807a6b6, `findings/basalt.md` (the owner's default since 2026-12-12).
Measured there on one RTX 3090: 115-152 tok/s, prompt ~5,200 tok/s, 8 cached conversations, 3 generations at once.

## Decisions
- Basalt (ildargiv 0.6.2 sm_86 portable, r2), not llama.cpp: 3x faster generation and 3.5x faster prompt reading.
- No system Python, no pip: Python 3.13.17 embeddable + the server's pinned wheels (and cuBLAS/NVRTC 13 wheels for the
  engine) unpacked into the release. Every download has a SHA-256 and size, including the 35 `tools`/`data` files
  the portable zip lacks (fetched from the tag's commit; test files and bench data left out).
- Basalt listens on a private port with the release key (`--api-key-file`); `basalt_gate.py` holds the model's port,
  passes only `/v1/*` and `/health`, admits 3 generations, answers 503 while the engine loads.
- Same manager as the other recipes: private release folder, probe with an Anthropic message and a tool call
  (thinking disabled), rollback, removal. A `.basalt` pack found by the inventory (`BASALTMF` header) is reused.

## Not verified yet
- Windows PowerShell 5.1 staging and start on the 3090 computer (first real install).
