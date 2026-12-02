# Local model: heretic Qwen3.8-Flash-Next 256K on Windows (Strata)

Source: matacoder/3090-ai-recepts @ 68dc8fa, `findings/strata-flash-next.md` (default since 2026-12-02).
Measured there: agent 4/4, sec-agent 18/18, long 7/7 up to 245K in 98 s, 42-50 tok/s on one RTX 3090 + 128 GB RAM.

## Decisions
- Strata, not llama.cpp: 2-4x faster on this model (expert cache in VRAM, DFlash2 drafter). One request at a time.
- Pinned inputs: Strata Terminal 0.2.24 archive (SHA-256), unsloth UD-Q4_K_XL @ f5d175de (4 shards), huihui-ai v2
  `patch-unsloth-all` + key @ cbc7fba1. Strata's engine and drafter come from its own signed feed at first start.
- The heretic weights are built on the computer: huihui's patch applied in place by our stdlib `gguf_patch.py`
  (same tensors as `--ablate-experts 2`, layers 0-48: 57 in shard 2, 39 in shard 3, checked). No `gguf`/`numpy`,
  no third-party script, metadata untouched. Disk: the model once (~111 GB), the patch is deleted after use.
- Same manager as the llama.cpp recipes: private release folder, loopback port, own key (env, never argv), probe
  with an Anthropic message and a tool call (thinking disabled), rollback, removal.
- Requirements checked before downloading: 24 GB NVIDIA, 120 GiB RAM, free disk.

- Files already on the computer are reused by name, size and pinned SHA-256: hard links for what is not patched
  (shards 1 and 4, the patch), copies for shards 2 and 3; download only for what is missing or different.
  Checked in PowerShell 7 on Linux with synthetic files; Windows PowerShell 5.1 not yet.

## Not verified yet (needs the 3090 computer)
- A full install and first start through DeckAway (`strata launch --no-tui` from a hidden process, engine download,
  first-start time under 40 minutes, `/v1/messages` answer and tool call).
