# Models DeckAway installs

DeckAway installs these from Settings → Local models, on the computer chosen there. Each is checked by SHA-256,
started on a private port with its own key and shown to agents only after a tool-use test. They then appear in
`models.py list` as `DeckAway:` rows.

## Qwen3.8 Flash-Next Heretic · 256K (Windows, NVIDIA)

- Qwen3.8 Flash-Next 125B-A6B (Unsloth UD-Q4_K_XL, four shards, ~104 GiB) with huihui-ai's abliteration patch
  applied by DeckAway: an uncensored model, answers what the stock one refuses.
- Served by Strata (pinned 0.2.24) with a 256K context, one request at a time, speculative drafting (DFlash2,
  Cyrillic draft vocabulary), vision off.
- Needs one 24 GB card and at least 120 GB of system memory. Anything else holding the card (LM Studio, games) makes it refuse to start.
- The first start downloads Strata's engine and draft model and reads all 111 GB once: minutes, not seconds.
  Files already on the computer (`%USERPROFILE%\models`, LM Studio, the Hugging Face cache, the extra folder)
  are reused when their checksum is the pinned one.
- Model id: `qwen3.8-flash-next-unsloth-custom-flash-next-huihui-abliterated-v2`.

## Qwen3.8 27B and Qwen3.8 27B Heretic · 128K (Linux, Windows, NVIDIA)

- Q4_K_M on llama.cpp, 128K context, one 24 GB card. Heretic is the uncensored build of the same model.

## Qwen3.5 9B Q4_K_M · 32K (macOS, Apple Silicon)

- llama.cpp with Metal in unified memory (16 GB or more, macOS 13.3+). The computer watches memory pressure
  while it loads and stops the model rather than swap.
