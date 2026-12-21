# Third-party notices

This package ships no third-party code, data or model weights. All code in
`participant_module/` was written by team LINK (MIT, see `LICENSE`).

At run time it uses, without shipping them:

| Component | Version | Licence | Source |
|---|---|---|---|
| Python packages of the common base (pypdfium2, torch, transformers, sentence-transformers, bitsandbytes) | as pinned in base `apctt-base-9e7fe1324bb6` | see the base | organizer's common base environment |
| BAAI/bge-base-en-v1.5 | a5beb1e3e68b9ab74eb54cfd186867f64f240e1a | MIT | organizer's model store (catalogue `bge-base-en-v1.5`) |
| cross-encoder/ms-marco-MiniLM-L6-v2 | 233902d25c440f23af6f7d6e94d2946bac0bee0a | Apache-2.0 | organizer's model store (catalogue `ms-marco-minilm-l6-v2`) |
| Qwen/Qwen3-4B-Instruct-2507 | cdbee75f17c01a7cc42f958dc650907174af0554 | Apache-2.0 | organizer's model store (catalogue `qwen3-4b-instruct-2507-nf4`) |
| Qwen/Qwen3-1.7B (fallback) | 70d244cc86ccca08cf5af4e1e306ecf908b1ad5e | Apache-2.0 | organizer's model store (catalogue `qwen3-1.7b`) |
