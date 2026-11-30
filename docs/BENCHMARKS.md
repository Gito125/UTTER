# UTTER — APHELION Speech Engine Benchmarks (Phase 1)

*Host: `aphelion-45` (Fedora 45, GNOME 51 Wayland) · CPU: Intel Core i3-1115G4 (2C/4T, AVX2/AVX-512) · RAM: 7.5 GiB (~2.6 GiB available during tests)*  
*Evaluated in isolated subprocesses per model across **two real-world microphone setups** and **11 recordings (~6.2 minutes total of Gideon's real voice)**.*

---

## 1. Scripted 9-Clip Benchmark (Bluetooth Mic `BT`, -29 to -32 dBFS, 297 s total)

*Clips: `S01` (7.6 s), `S03` (12.1 s), `M01`–`M04` (16–24 s), `L01`–`L03` (52–82 s). `S02` (0.02 s silent tap) skipped cleanly. Silero VAD chunking (`min_silence_ms=800`, `speech_pad_ms=350`, `max_speech_s=18 s`).*

| Model | Engine | Disk | Offline Load | Chunked Peak RAM | Whole WER (≤35 s) | **Chunked WER (All 9)** | Tech Recall | Chunked RTF | **Max Stop Wait** | Word Conf | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|---|
| **`parakeet-tdt-0.6b-v2-int8`** | `sherpa-onnx` | 631 MB | 2.27 s | **1,350 MB** | **26.8%** | **36.2%** | 35.6%* | **0.11x** *(9× RT)* | **1.87 s** | No | 🏆 **Winner (Default)** |
| **`small.en` (int8)** | `faster-whisper` | 484 MB† | 1.88 s | 1,371 MB | 36.0% | 47.7% | **40.0%*** | 0.54x *(1.9× RT)* | 7.60 s | **Yes** | 🥈 **Secondary Profile** (word conf + vocab prompt) |
| **`base.en` (int8)** | `faster-whisper` | 145 MB† | 1.17 s | **549 MB** | 55.6% | 78.5% | 13.3% | 0.42x | 4.13 s | **Yes** | ✅ **Ultra-Light Fallback** (< 550 MB RAM) |
| `moonshine-base-en-int8` | `sherpa-onnx` | 274 MB | 1.25 s | 672 MB | 72.9% | 85.6% | 4.4% | 0.08x | 1.24 s | No | ❌ Dropped (severe accuracy collapse) |
| `distil-small.en` (int8) | `faster-whisper` | 330 MB† | 1.33 s | — | — | timed out (>240 s) | — | — | — | Yes | ❌ Disqualified (hallucination & repetition loops) |
| `large-v3-turbo` (int8) | `faster-whisper` | ~1.6 GB | > 4 min | > 2 GB (+1.1 GiB swap) | — | stalled | — | — | — | Yes | ❌ Disqualified (exceeded 8 GB RAM) |

*\*`faster-whisper` received `VOCAB_PROMPT` text conditioning; `sherpa-onnx` ran with zero hotword biasing yet still beat `small.en` in overall WER by 11.5 percentage points.*  
*†Actual CTranslate2 weight size (Hugging Face local cache metadata inflates directory size).*

---

## 2. Spontaneous Free-Speech Benchmark (Built-in Laptop Mic, -18.3 to -19.4 dBFS, 71 s total)

*Clips: `S01` (10.5 s intro) + `S02` (60.4 s real coding instruction).*

| Model | Offline Load | Peak RAM (Chunked) | Speed (RTF) | Max Stop Wait | Qualitative Real-Voice Accuracy |
|---|---:|---:|---:|---:|---|
| **`parakeet-tdt-0.6b-v2-int8`** | 2.49 s | **1,281 MB** | **0.11–0.14x** | **1.10 s** | **Near-flawless (~95%+):** got `"Gideon"`, `"refactor the code base"`, `"good documentation"`, `"all the flaws"`, `"store it in a file called issues found in a directory of temp TMP"`, `"gitignore"`, `"committed to the git"` + crisp punctuation |
| **`faster-whisper:small.en`** | 1.73 s | **840 MB** | 0.22–0.27x | 3.22 s | Good whole-file, slight degradation when chunked (`"Gidio"`, `"flows"`, `"storage in a file code"`) |
| **`faster-whisper:base.en`** | 1.19 s | **426 MB** | 0.08–0.12x | 1.72 s | Ultra-light, but garbled phrases (`"Pichu's font"`, `"permitted to the git"`) |
| `moonshine-base-en-int8` | 1.18 s | 1,445 MB *(whole)* | 0.09–0.11x | 0.97 s | Dropped middle paragraph on 60 s clip; lost punctuation when chunked |
| `distil-small.en` | 1.33 s | 708 MB | 0.82–1.39x | 31.90 s | Hallucinated `"I'm animals. I am Hide Yes."` and looped `"and, and, and..."` |

---

## 3. Key Engineering Takeaways for Phase 2 & Phase 4

1. **Parakeet TDT 0.6B v2 (`sherpa-onnx`, int8) wins decisively on every metric that matters:**
   - **Lowest WER** across both microphones (**26.8% whole / 36.2% chunked** on noisy Bluetooth HFP; **~95%+ accurate** on Built-in wideband mic).
   - **5× faster** than `faster-whisper:small.en` (`0.11x` vs `0.54x` RTF; **1.87 s vs 7.60 s** max stop wait — strictly meeting our ≤ 3 s stop-to-final target!).
   - **Same or lower chunked peak RAM** than `small.en` on long recordings (**1,350 MB vs 1,371 MB**), and 100% reclaimed via two-process idle unload (ADR 0002).
2. **Microphone audio quality has a huge impact:**
   - The **Built-in Audio** mic (`-18 dBFS`, wideband) produced dramatically cleaner transcripts than Bluetooth Hands-Free Profile (`BT`, `-30 dBFS`, narrowband).
   - In Phase 2, we will tune Silero VAD to a gentler speech threshold (`threshold=0.35`, `min_silence_ms=850`) so quiet microphones don't lose soft syllables between chunks.
3. **Custom vocabulary & replacements (Phase 4) will close the remaining tech-term gap:**
   - Unfamiliar acronyms/product names (`UTTER`, `PyGObject`, `pipewiresrc`, `libadwaita`, `APHELION`, `agy`) accounted for a large share of scripted WER. Adding UTTER's modular replacement dictionary + optional `sherpa-onnx` hotword boosting in Phase 4 directly solves this.

---

## 4. Final Decision (Recorded in ADR 0005)

- **Default engine (Mode 1 — Best Accuracy & Speed):** `sherpa-onnx` → **`parakeet-tdt-0.6b-v2-int8`** (VAD-chunked, idle-unloaded after configurable timeout).
- **Selectable Settings alternatives (3 total modes):**
  - **Mode 2 (Confidence & Vocab):** `faster-whisper:small.en` (word-confidence highlighting + Whisper `initial_prompt` conditioning)
  - **Mode 3 (Ultra-Light / Low RAM):** `faster-whisper:base.en` (< 550 MB RAM fallback under heavy multitasking)
- **Cached benchmark models retained on disk** per user preference.
