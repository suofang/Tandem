<p align="center"><img src="desktop/assets/icon.png" width="88" alt="Tandem's blue and teal download arrow logo"></p>
<h1 align="center">Tandem</h1>
<p align="center"><strong>AI model and dataset download manager</strong></p>
<p align="center">Desktop GUI and terminal TUI for Hugging Face, ModelScope, Civitai, Ollama, and Kaggle.</p>
<p align="center">English · <a href="README_zh.md">简体中文</a></p>
<p align="center"><a href="https://github.com/suofang/Tandem/releases/latest">Download Tandem</a> · <a href="#quick-start">Quick start</a> · <a href="#development">Development</a></p>

## Why Tandem?

Search across model and dataset catalogs, choose the files you need, and track long downloads from either the desktop or your terminal. Both interfaces share the same local queue, history, and settings. Tandem is built for AI research, learning, local AI, and ComfyUI workflows.

## Two ways to open Tandem

### Desktop GUI

Open **Tandem** from your applications menu. Filter queued and completed downloads by status or source, and see file progress, transfer speed, and time remaining.

![Tandem desktop download workbench in English with the Vivid theme](docs/screenshots/download-workbench.en.png)

<details>
<summary>Resource library, file selection, and settings</summary>

![Tandem resource library in English](docs/screenshots/resource-library.en.png)

![Tandem file tree and wildcard filter in English](docs/screenshots/file-selection.en.png)

![Tandem language and download settings in English](docs/screenshots/settings.en.png)

</details>

### Terminal TUI

Run `tdm` or `tdm tui` to open the interactive terminal interface. Use the **Resources**, **Queue**, **History**, and **Settings** tabs from the terminal.

![Tandem terminal download queue in English](docs/screenshots/terminal-queue.en.png)

The screenshots show sample download tasks. Choose **Settings → Language** to switch the interface to English or Simplified Chinese. In the desktop app, **Settings → Appearance** also offers Subtle, Minimal, and Vivid themes. Vivid is the default. Select a theme to preview it, then save to keep it.

## Features

- **Search and download** by name, repository ID, or supported URL. Choose a source, version or tag, and individual files or directories.
- **Manage transfers** with parallel downloads, pause and resume, retries, and live speed and ETA. Open a task’s destination folder or source page, copy its download URL, or delete the task.
- **Keep downloads running** in a separate worker when the desktop or terminal closes. The desktop tray shows the active queue and its progress.
- **Configure network access** with mirror fallback, an HTTP(S) proxy, and per-source access tokens stored in your system credential store.
- **Save for ComfyUI or Ollama** by downloading selected checkpoints directly to a ComfyUI model folder or preserving the Ollama registry layout.

## Supported sources

| Source | CLI option | Content | Example reference |
| --- | --- | --- | --- |
| Hugging Face | `--source hf` | Models, datasets, directories, and files | `hf:google-bert/bert-base-uncased` |
| ModelScope | `--source ms` | Models, datasets, directories, and files | `ms:Qwen/Qwen2.5-0.5B-Instruct` |
| Civitai | `--source civitai` | Models, versions, and files | Model name, numeric ID, or model page URL |
| Ollama | `--source ollama` | Registry manifests and layers | `ollama:tinyllama:latest` |
| Kaggle | `--source kaggle` | Datasets and files | `kaggle:uciml/iris` |

For an unqualified `namespace/repository`, Tandem checks Hugging Face, ModelScope, and Kaggle in that order. Choose a source or paste its URL to resolve duplicate names. For Civitai, specify a version with `modelVersionId` in the URL or with `--revision`.

## Installation

Download the installer for your platform from the [latest GitHub release](https://github.com/suofang/Tandem/releases/latest). Each release includes `SHA256SUMS.txt`.

| Platform | Package |
| --- | --- |
| Windows x64 | `.exe`. Select **Add tdm to my PATH** during setup to use the terminal command. |
| macOS Apple Silicon or Intel | `.pkg` for your CPU architecture |
| Linux x64 | `.deb` for Debian-based distributions |

## Quick start

1. Open **Resources** in the desktop app or TUI, then search by keyword. If you know the repository ID or URL, use **Add download**.
2. Open the file list and select a file or a folder in the tree. Add a wildcard, choose a version, or change the destination as needed.
3. Queue the download. Track progress from **Downloads** in the desktop app or **Queue** in the TUI.

In the desktop task table, Ctrl-click (⌘-click on macOS) selects individual tasks and Shift-click selects a range. Right-click to act on the selection. The **Resume all**, **Pause all**, and **Delete all** controls apply to the current filtered list. Deletion keeps local files unless you select the checkbox to delete them too. In the TUI, press Enter on a task or choose **Download actions** to act on that row.

Tandem saves to `~/Downloads/Tandem/<source>/<type>/<repository>` by default. Use **Save directly to this folder** or `--flat --output <directory>` to save files into an existing ComfyUI model folder. For Ollama, Tandem preserves `blobs/` and `manifests/`. After downloading all required layers, point `OLLAMA_MODELS` at the destination.

Tandem keeps partial downloads as `.tdm-part` files. It resumes when the server supports HTTP Range and Tandem can verify the resource identity. It checks file length and SHA-256 when available.

## CLI and automation

```bash
tdm search qwen --source hf --kind model
tdm search iris --kind dataset --json
tdm files 'https://huggingface.co/datasets/stanfordnlp/imdb/tree/main/plain_text'
tdm download stanfordnlp/imdb --source hf --kind dataset --glob '*.parquet' -o ./datasets
tdm download 'https://civitai.com/models/4201?modelVersionId=130072' --glob '*.safetensors'
tdm download ollama:tinyllama:latest -o ./ollama-models
tdm status --follow
tdm history
tdm pause 1
tdm resume 1
tdm settings --set workers=6
```

Use `files` to preview and `download --wait` to wait for transfers. Use `--json` with search, files, download, status, or history for scripting.

In wildcard filters, `*` matches characters, `?` matches one character, and a complete `**` segment spans directories. A pattern with no slash, such as `*.safetensors`, matches at any depth. A pattern such as `data/**/*.parquet` matches files under `data` from the resource root. The CLI also accepts `--filter REGEX`.

## Settings

- **Access tokens.** Open **Settings → Site tokens** for Hugging Face, Civitai, ModelScope, or Kaggle. Tokens go to the relevant official HTTPS endpoint. Mirror requests and cross-domain redirects omit them. On Linux, the token store requires a Secret Service provider such as GNOME Keyring. Headless environments can use `HF_TOKEN`, `CIVITAI_TOKEN`, `MODELSCOPE_API_TOKEN`, or `KAGGLE_API_TOKEN`. Environment variables take priority. Gated resources require approval from the source.
- **Mirrors.** The `auto` region setting uses the local region and time zone. Use `cn` to prioritize mirrors and `global` to use the configured proxy or origin. Enter comma-separated mirror URLs in fallback order for Hugging Face, Civitai, or Ollama. Hugging Face defaults to `https://hf-mirror.com`. Ollama mirrors serve registry downloads and search uses the official catalog. ModelScope uses its official site.
- **Proxy.** Enter an HTTP(S) proxy such as `http://127.0.0.1:7890`. The enable switch keeps the address when disabled and returns routing to the system settings.
- **Local state.** Set `TDM_HOME` to give a test run its own queue and settings. Linux desktops need a system tray provider, such as the AppIndicator extension for GNOME, to show the tray icon.

## Development

The desktop client uses Electron, HTML5, and Tailwind CSS. The TUI uses Textual. Nuitka builds the Python download engine and `tdm` as one executable, which the desktop installer bundles.

To run from source, install Python 3.11+ and Node.js 22.12+.

```bash
python -m pip install .
npm ci --prefix desktop
npm --prefix desktop start
```

Run `tdm` in another terminal for the TUI. Run the tests with `python -m unittest discover -s tests -v` and `npm --prefix desktop test`.

For installer builds, install `packaging/requirements.txt` in the same Python environment. Use `bash packaging/linux.sh` with a C compiler and Python headers, `packaging/windows.ps1` with Visual Studio C++ tools and Inno Setup 6, or `bash packaging/macos.sh` with Xcode Command Line Tools. A `vX.Y.Z` tag triggers the multi-platform build and release workflow. [Design notes (Simplified Chinese)](docs/design.md) · [Build workflow](.github/workflows/packages.yml)

## Contributing

Report reproducible issues or propose changes on GitHub. Include the Tandem version, operating system, source, and steps to reproduce. [Issues](https://github.com/suofang/Tandem/issues) · [Releases](https://github.com/suofang/Tandem/releases)

## License

Tandem is available under the Apache License 2.0. Models and datasets follow the terms of their respective providers and authors. [LICENSE](LICENSE)
