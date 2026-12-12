# Models DeckAway installs

DeckAway installs these from Settings → Local models, on the computer chosen there. Each is checked by SHA-256,
started on a private port with its own key and shown to agents only after a tool-use test. They then appear in
`models.py list` as `DeckAway:` rows.

## Qwen4 35B-A3B Heretic · Basalt · 256K (Windows, NVIDIA Ampere)

- The owner's default local model since 2026-12-12, first in the Windows menu. The Qwen4 below without refusals
  (XSTest unsafe: 6 of 40 refused, the stock pack 40), the same quality (AIME 28/30, MMLU-Pro 120/140), a little faster:
  150-176 tok/s.
- Built on the computer from synthetic0x's heretic GGUF with Basalt's converter, the MTP head taken from the stock
  pack: a ~36 GB GGUF and the ~34 GiB stock pack are downloaded (or reused), converted in a few minutes and removed.
  The result must match the pinned checksum. A pack already converted the same way is reused.
- Like the stock one: three answers at once, eight conversations cached, so several agents or `deck-local` workers
  can work in parallel. Model id: `qwen4-35b-a3b-heretic-basalt`.

## Qwen4 35B-A3B · Basalt · 256K (Windows, NVIDIA Ampere)

- Qwen4-35B-A3B with its MTP head (UD-Q4_K_M, ~34 GiB) on Basalt, ildargiv's build for RTX 30xx (sm_86): the owner's
  everyday local model on 2026-12-12 before the heretic one. 115-152 tok/s, a long prompt read at ~5,000 tok/s, 256K context.
- Up to three answers at once, more wait their turn; eight conversations stay cached, so an agent's next turn
  starts in about a second even at 100K of context. Thinks before answering unless told not to.
- Needs one 24 GB card, little system memory. The first answer after a start takes ~30 s (warm-up).
- A pack already in `%USERPROFILE%\basalt\models` or `%USERPROFILE%\models` is reused when its checksum is the pinned one.
- Model id: `qwen4-35b-a3b-basalt`. Weaker than Flash-Next on hard first-try code and on facts; censored.

## Qwen3.8 Flash-Next · Basalt · 256K (Windows, NVIDIA Ampere)

- For hard tasks: Qwen3.8 Flash-Next (UD-IQ4_XS, ~91 GiB) on Basalt, 58-71 tok/s (faster than on Strata), stock
  (censored), experts kept in system memory: needs ~95 GB of free RAM and one 24 GB card.
- One answer at a time (parallel requests crash its engine), four conversations cached. Starting takes minutes.
- Model id: `qwen3.8-flash-next-basalt`. Only one Basalt model runs on the card at a time.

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
