<div align="center">

# Agastya (अगस्त्य)

**Open-source, hands-free voice & screen AI agent for macOS.**  
*Revolving Floating AI Light · Zero-Subprocess CoreGraphics · Action Batching · Any Model (Cloud or 100% Local)*

**[🌐 Live Website: shubhransh-gupta.github.io/agastya](https://shubhransh-gupta.github.io/agastya/)**

[![License: MIT](https://img.shields.io/badge/License-MIT-orange.svg)](LICENSE)
[![macOS 14+](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-black.svg)](#quick-start)
[![Swift 6](https://img.shields.io/badge/Swift-6-F05138.svg)](#architecture)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](#quick-start)

</div>

---

**Agastya** (*named after Rishi Agastya*) is a free, MIT-licensed, model-agnostic alternative to **OpenAI Skydive** and **FreeFall**. It floats unobtrusively on your macOS desktop, listens hands-free via Apple Speech Recognition, sees your screen, and drives any Mac app with sub-millisecond native `CGEvent` execution.

## Why Agastya?

| Feature | OpenAI Skydive | FreeFall | **Agastya (अगस्त्य)** |
| :--- | :---: | :---: | :---: |
| **Open Source (MIT)** | ❌ | ✅ | ✅ |
| **Bring Any Model** (Gemini, Claude, GPT, DeepSeek, OpenRouter) | ❌ | ✅ | ✅ |
| **100% Offline Local Mode** (Ollama / LM Studio) | ❌ | ✅ | ✅ |
| **Always-On Floating HUD** (`NSPanel`, all Spaces) | ✅ | Menu Bar | ✅ |
| **Hands-Free Voice Auto-Run** (`⌥Space` + silence commit) | ✅ | Push-to-talk | ✅ |
| **Multi-Action Batching** (up to 4 steps per VLM turn) | ✅ | Streaming | ✅ |
| **Zero-Subprocess `CGEvent` Mouse & Scroll** | Native | Native | ✅ |
| **Safety Gate + `Esc × 2` Kill Switch** | ✅ | ✅ | ✅ |

## Architecture

```mermaid
flowchart LR
    U["Voice (SFSpeechRecognizer) / Text"] --> HUD["Floating SwiftUI HUD (Agastya.app)"]
    HUD <-->|"Local WebSocket ws://127.0.0.1:8765"| B["Python Brain (AgastyaAgent)"]
    B -->|"Persistent HTTP Pool + Action Batching"| VLM["Gemini / Claude / OpenAI / Ollama"]
    B -->|"Safety Gate"| SG["Confirmation Prompt"]
    HUD -->|"CGEvent / NSWorkspace"| OS["macOS Desktop & Apps"]
```

### Speed Optimizations
1. **Multi-Action Batching**: Plans up to 4 deterministic steps per VLM round-trip (e.g., `open_app` → `cmd+l` → `type + submit`), cutting multi-step tasks by 3–4×.
2. **Zero-Subprocess `CGEvent`**: Direct `ctypes` bindings to `CoreGraphics` in Python CLI mode and native `CGEvent` in `Agastya.app` execute clicks and scrolls in `< 2ms`.
3. **Persistent HTTP Connection Pooling**: Reuses `httpx.AsyncClient` connections across steps with automatic exponential backoff on `429`/`503`.
4. **Fast Screen Pipeline**: Direct JPEG capture (`1280px` max width) minimizes payload size and upload time.

## Quick Start

```bash
git clone https://github.com/shubhransh-gupta/agastya.git
cd agastya

# 1. Try offline demo immediately (zero API key, zero permissions)
make setup
make demo

# 2. Build Python brain + self-starting Agastya.app in one command
make app
open build/Agastya.app

# 3. Configure your model (Gemini, OpenAI, Anthropic, or 100% local Ollama)
uv run agastya config --provider gemini --api-key "YOUR_API_KEY"
# Or 100% offline with Ollama:
# uv run agastya config --provider ollama --model qwen2.5vl:7b

# 4. Check permissions, readiness.json, and live model ping
uv run agastya doctor --ping
cat ~/Library/Application\ Support/Agastya/readiness.json
```

### Package & Benchmark

```bash
make dmg          # builds dist/Agastya-macOS.dmg + dist/SHA256SUMS
make bench-speed  # runs offline latency benchmark -> BENCHMARKS.md
```

- Press **`Option + Space`** anywhere to toggle hands-free voice listening (auto-submits after you pause speaking).
- Press **`Esc` twice** at any time to immediately halt execution.
- Switch between **Dry-Run**, **Guide** (visual target ring without clicking), and **Drive** (live OS control) right in the floating HUD.

### Standalone CLI Mode

```bash
# Safe Dry-Run (default)
uv run agastya run "Open Google Chrome and search for AI news"

# Live Drive Mode
uv run agastya run --live "Open Chrome, go to linkedin.com, and scroll down"
```

## Contributing

Contributions, issues, and feature requests are welcome! See [LICENSE](LICENSE) (MIT).
