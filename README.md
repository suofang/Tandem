# Tandem · AI Model & Dataset Download Manager

Search and download AI models and datasets from Hugging Face, ModelScope, Civitai, Ollama, and Kaggle. Tandem offers a desktop download manager and the `tdm` TUI and CLI, with resumable downloads, parallel transfers, and mirror and proxy support for ComfyUI and local AI workflows.

面向 AI 科研、学习与 ComfyUI 用户的模型和数据集下载管理器。Tandem 桌面应用与 `tdm` 命令行共用本机下载队列。

## Desktop preview

![Tandem download workbench in English, showing status and source filters, progress, transfer speed, and time left](docs/screenshots/download-workbench.en.png)

<details>
<summary>Resource search, file selection, and settings</summary>

![English resource library with a Hugging Face model search](docs/screenshots/resource-library.en.png)

![English file selection dialog with a directory tree and wildcard filter](docs/screenshots/file-selection.en.png)

![English settings dialog with a language selector, download preferences, and network settings](docs/screenshots/settings.en.png)

</details>

界面图使用英文和演示下载任务。桌面和 TUI 共用语言设置，可在 **Settings → Language** 中切换简体中文或英语。

## 快速开始

从 [GitHub Releases](https://github.com/suofang/Tandem/releases) 下载平台安装包，安装后打开 **Tandem** 图标进入独立桌面窗口。在终端运行 `tdm` 或 `tdm tui` 打开交互式终端界面。

最小化桌面窗口后，点击系统托盘图标可以恢复窗口，打开托盘菜单可查看下载队列和进度。选择「退出 Tandem」会关闭桌面应用，已启动的下载由独立进程继续处理。Linux 的托盘显示依赖桌面环境提供系统托盘，例如 GNOME 的 AppIndicator 扩展。

从源码运行需安装 Python 3.11+ 和 Node.js 22.12+：

```bash
python -m pip install .
npm ci --prefix desktop
npm --prefix desktop start
```

桌面界面使用 HTML5 + Tailwind CSS 和 Electron 独立窗口。终端界面使用 Textual。两者共用原有本地任务、历史和设置数据。

### 命令行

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

`files` 用于预览，`download --wait` 等待传输结束。搜索页可打开原始页面，直接下载区可粘贴名称或 URL。文件预览窗口支持从目录树勾选文件或整组目录，并可指定版本和保存目录。

路径通配符中，`*` 匹配任意数量的字符，`?` 匹配单个字符，`**` 作为完整路径段可跨目录。不带斜杠的 `*.safetensors` 匹配各层目录中的同类文件。带斜杠的 `data/**/*.parquet` 从资源根目录匹配 `data` 及其子目录。留空显示全部文件。已有脚本可以继续使用 CLI 的 `--filter REGEX`。

默认路径为 `~/Downloads/Tandem/<来源>/<类型>/<仓库>`。ComfyUI 可用 `--flat --output <ComfyUI 模型目录>` 直接保存选定文件。Ollama 总是按 `blobs/` 和 `manifests/` 布局写入输出目录。完整下载后可将 `OLLAMA_MODELS` 指向该目录。只下载选定的 blob 或 manifest 适合核对文件，完整模型还需要其所有依赖层。

## 来源与识别

| 来源 | 参数 | 内容 | 粘贴示例 |
| --- | --- | --- | --- |
| Hugging Face | `hf` | 模型、数据集、目录与单文件 | `hf:google-bert/bert-base-uncased` |
| ModelScope | `ms` | 模型、数据集、目录与单文件 | `ms:Qwen/Qwen2.5-0.5B-Instruct` |
| Civitai | `civitai` | 模型、版本与文件 | 数字模型 ID、模型名称或模型页 URL |
| Ollama | `ollama` | Registry manifest、配置和各层 | `tinyllama:latest` |
| Kaggle | `kaggle` | 数据集与文件 | `kaggle:uciml/iris` |

未指定来源的 `命名空间/仓库` 按 Hugging Face、ModelScope、Kaggle 顺序匹配。重名时用来源参数或原始 URL 明确选择。Civitai 模型 URL 的 `modelVersionId` 或 `--revision` 可指定版本。下载权限及模型许可证由来源站点管理。

### 登录下载站点

在桌面 **设置 → 下载站点登录** 选择 Hugging Face、Civitai、ModelScope 或 Kaggle，粘贴站点生成的访问令牌并保存。TUI 的 **Settings → Download-site access tokens** 也能设置或移除令牌。令牌保存在系统凭据库中，桌面、终端和后台下载共用。Linux 需要运行兼容 Secret Service 的凭据服务，例如 GNOME Keyring。

令牌仅用于相应站点的 HTTPS 官方端点，镜像与跨域重定向会省略令牌。完成上游站点的使用条款确认或访问审批后，再下载受限资源。Kaggle 使用新版 API 令牌。

在无桌面环境中可使用 `HF_TOKEN`、`CIVITAI_TOKEN`、`MODELSCOPE_API_TOKEN` 或 `KAGGLE_API_TOKEN`。显式设置的环境变量优先生效。

### 网络

- `auto` 根据本机地区和时区选择策略。`cn` 强制优先使用已配置的镜像，`global` 使用代理配置或原站。
- Hugging Face 默认配置公开镜像 `https://hf-mirror.com`，可在设置中覆盖。ModelScope 使用原站。Civitai 和 Ollama 的兼容镜像地址由用户配置，代理可覆盖其余外部访问。Ollama 镜像用于 Registry，目录检索使用 Ollama 官网。
- 镜像地址可填多个 HTTPS 源站，以英文逗号分隔，例如 `https://hf-mirror.com, https://hf-mirror.example`。镜像按顺序尝试，随后回退到代理或原站。示例中的 `.example` 地址需替换为实际镜像。
- HTTP(S) 手动代理可独立启用或停用。关掉开关会保留地址，并使用系统网络设置。例如 `tdm settings --set proxy=http://127.0.0.1:7890` 配置并启用手动代理，`tdm settings --set proxy_enabled=false` 暂停使用该地址。

独立后台线程池并行下载多个文件。队列显示各文件的速度和预计剩余时长，历史记录可复制保存路径或打开所在目录。中断后保留 `.tdm-part`，在服务支持 Range 且资源身份可确认时续传。可用的文件长度和 SHA-256 用于校验。使用 `TDM_HOME` 可以隔离队列和设置。不同版本如果指向已占用的目录，可用不同的输出目录分别保存。

## 开发与构建

Nuitka 将 Python 下载引擎和命令行编译成单文件 `tdm`。Electron 安装包携带同一个二进制。构建工具链需要 Linux 的 GCC 或 Clang 与 Python 开发头文件、Windows 的 Visual Studio C++ 工具，或 macOS 的 Xcode Command Line Tools。


```bash
python -m pip install . -r packaging/requirements.txt
python -m unittest discover -s tests -v
npm ci --prefix desktop
npm --prefix desktop test
```

- Linux amd64 等构建架构：`bash packaging/linux.sh`，生成 `.deb` 和独立命令。构建机的 glibc 版本决定安装包的最低依赖。
- Windows x64：安装 Inno Setup 6，运行 `powershell -ExecutionPolicy Bypass -File packaging/windows.ps1`，生成安装程序。
- macOS：在相应架构上运行 `bash packaging/macos.sh`，生成 `.pkg`。面向外部发布时需要签名和公证。
- 推送 `vX.Y.Z` 标签后，GitHub Actions 分别构建 Linux、Windows、macOS 安装包，全部成功后发布到对应 GitHub Release。下载页同时提供 SHA-256 校验文件。
- 发布前在 `pyproject.toml`、`tandem/__init__.py` 和 `desktop/package.json` 更新版本号，更新 npm 锁文件并运行测试。

  ```bash
  git tag -a vX.Y.Z -m 'Tandem X.Y.Z'
  git push origin vX.Y.Z
  ```

选型与开发计划见 [设计记录](docs/design.md)。

## 0.2.4

- 桌面工作台合并下载队列和历史，支持状态与来源筛选、逐任务速度和剩余时间。
- 资源库和设置使用独立弹框。文件选择支持目录树和通配符，下载历史支持复制路径和打开所在目录。
- 桌面和 TUI 支持简体中文与英语，新增多镜像配置和手动代理开关，并修复部分单来源搜索场景。

## 0.2.3

- 增加下载站点登录设置，支持保存、替换和移除访问令牌。

## 0.2.2

- 修复 Windows 后台下载进程在锁竞争时的权限错误。
- 更新 Apple Silicon 的 GitHub Actions 构建环境。

## 0.2.1

- `tdm` 和桌面下载引擎统一使用 Nuitka 打包。构建时会验证桌面进程退出后，后台下载仍能完成。

## 0.2.0

- 独立 H5 桌面窗口、系统托盘及实时下载进度。
- `tdm` 进入 TUI。原有脚本式子命令继续可用。
- 桌面壳包含 Chromium。仅需要终端操作时，可使用独立的 `tdm` 二进制。

## 0.1.0 范围

真实小文件下载验证覆盖 Hugging Face、ModelScope 模型和数据集、Kaggle、Ollama。Civitai 适配器通过本地固件测试，本次运行环境的真实 API 请求返回 HTTP 403。已经构建 Linux 安装包。Windows 与 macOS 使用各自的构建脚本，尚待对应平台实测。
