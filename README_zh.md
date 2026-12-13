<p align="center"><img src="desktop/assets/icon.png" width="88" alt="Tandem 蓝青渐变下载箭头图标"></p>
<h1 align="center">Tandem</h1>
<p align="center"><strong>AI 模型与数据集下载管理器</strong></p>
<p align="center">在桌面和终端搜索并下载 Hugging Face、ModelScope、Civitai、Ollama 和 Kaggle 的资源。</p>
<p align="center"><a href="README.md">English</a> · 简体中文</p>
<p align="center"><a href="https://github.com/suofang/Tandem/releases/latest">下载 Tandem</a> · <a href="#快速开始">快速开始</a> · <a href="#开发与构建">开发与构建</a></p>

## 为什么选择 Tandem？

跨站点搜索模型和数据集，选取所需文件，并在桌面或终端跟踪长时间下载。两个界面共用本地下载队列、历史和设置，适用于 AI 科研、学习、本地 AI 和 ComfyUI 工作流。

## 两种使用入口

### 桌面 GUI

从应用菜单打开 **Tandem**，按状态或来源筛选任务，查看各文件的下载进度、传输速度和预计剩余时间。

![Tandem 中文桌面下载工作台，使用活泼皮肤](docs/screenshots/download-workbench.zh-CN.png)

<details>
<summary>资源库、文件选择和设置</summary>

![Tandem 中文资源库](docs/screenshots/resource-library.zh-CN.png)

![Tandem 中文文件树和通配符筛选](docs/screenshots/file-selection.zh-CN.png)

![Tandem 中文语言与下载设置](docs/screenshots/settings.zh-CN.png)

</details>

### 终端 TUI

运行 `tdm` 或 `tdm tui` 打开交互式终端界面，可在「资源库」「下载队列」「下载历史」和「设置」之间切换。

![Tandem 中文终端下载队列](docs/screenshots/terminal-queue.zh-CN.png)

截图包含演示下载任务。可在 **设置 → 界面语言** 切换简体中文或英语。桌面端的 **设置 → 界面** 还提供「低调」「简约」「活泼」三套皮肤，默认使用「活泼」，选中可即时预览，保存后保留选择。

## 功能

- **跨站点搜索与下载**。输入关键词、仓库 ID 或站点链接，可指定来源、版本或标签，并选择单个文件或整个目录。
- **下载任务管理**。支持并行传输、暂停、恢复和重试，显示实时速度和预计剩余时间。每条任务均可打开所在目录或来源网站、复制下载地址或删除。
- **后台下载**。关闭桌面或终端后，已启动的下载由独立进程继续处理。桌面托盘可查看活动队列和进度。
- **网络与访问配置**。配置镜像回退、HTTP(S) 代理和站点访问令牌。令牌保存在系统凭据库。
- **适配 ComfyUI 与 Ollama**。支持直接保存到 ComfyUI 模型目录，并保留 Ollama 的 Registry 文件结构。

## 支持的来源

| 来源 | 命令行参数 | 内容 | 引用示例 |
| --- | --- | --- | --- |
| Hugging Face | `--source hf` | 模型、数据集、目录和文件 | `hf:google-bert/bert-base-uncased` |
| ModelScope | `--source ms` | 模型、数据集、目录和文件 | `ms:Qwen/Qwen2.5-0.5B-Instruct` |
| Civitai | `--source civitai` | 模型、版本和文件 | 模型名称、数字 ID 或模型页 URL |
| Ollama | `--source ollama` | Registry 清单和模型层 | `ollama:tinyllama:latest` |
| Kaggle | `--source kaggle` | 数据集和文件 | `kaggle:uciml/iris` |

未指定来源的 `命名空间/仓库` 按 Hugging Face、ModelScope、Kaggle 的顺序匹配。遇到重名时可指定来源，或粘贴原始链接。Civitai 可通过链接中的 `modelVersionId` 或 `--revision` 指定版本。

## 安装

从 GitHub 下载对应平台的安装包。每个版本提供 `SHA256SUMS.txt` 校验文件。[下载最新版本](https://github.com/suofang/Tandem/releases/latest)

| 平台 | 安装包 |
| --- | --- |
| Windows x64 | `.exe`。如需使用终端命令，安装时勾选 **Add tdm to my PATH**。 |
| macOS Apple 芯片或 Intel | 选择对应架构的 `.pkg` |
| Linux x64 | 面向 Debian 系发行版的 `.deb` |

## 快速开始

1. 打开桌面或终端的「资源库」，输入关键词搜索。已知仓库 ID 或链接时，可使用「直接下载」。
2. 打开文件列表，在目录树中勾选文件或目录。可按需输入通配符、选择版本并更改保存目录。
3. 将文件加入队列。通过桌面下载工作台或终端「下载队列」查看进度。

在桌面任务表中，用 Ctrl（macOS 为 ⌘）逐条多选，用 Shift 选择连续范围。右击可对所选任务操作。「全部恢复」「全部暂停」「全部删除」作用于当前筛选结果。删除默认保留本地文件，可勾选同时删除。终端中选中任务后按 Enter，或选择「下载操作」，即可操作当前行。

默认保存路径为 `~/Downloads/Tandem/<来源>/<类型>/<仓库>`。勾选「直接保存到此目录」，或传入 `--flat --output <目录>`，即可保存到已有的 ComfyUI 模型目录。Ollama 下载会保留 `blobs/` 与 `manifests/`，完整下载所需模型层后可将 `OLLAMA_MODELS` 指向保存目录。

中断后会保留 `.tdm-part`。当站点支持 HTTP Range 且可确认资源身份时，Tandem 会续传。文件长度和 SHA-256 可用时用于校验。

## 命令行与自动化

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

使用 `files` 预览文件，使用 `download --wait` 等待下载结束。搜索、文件列表、下载、队列状态和历史均支持 `--json`。

在路径通配符中，`*` 匹配任意字符，`?` 匹配单个字符，完整路径段 `**` 可跨目录。`*.safetensors` 这样的无斜杠模式匹配各层目录。`data/**/*.parquet` 从资源根目录匹配 `data` 及其子目录。命令行也支持 `--filter REGEX`。

## 设置

- **访问令牌**。在 **设置 → 站点令牌** 中配置 Hugging Face、Civitai、ModelScope 或 Kaggle 的令牌。令牌仅用于对应站点的官方 HTTPS 端点，镜像和跨域重定向请求会省略令牌。Linux 需要 GNOME Keyring 等 Secret Service 凭据服务。无桌面环境可使用 `HF_TOKEN`、`CIVITAI_TOKEN`、`MODELSCOPE_API_TOKEN` 或 `KAGGLE_API_TOKEN`，环境变量优先生效。受限资源需先在来源站点获得访问权限。
- **镜像**。地区策略 `auto` 根据本地地区和时区选择路由，`cn` 优先镜像，`global` 使用代理或原站。Hugging Face、Civitai 和 Ollama 支持用英文逗号分隔多个镜像地址，按填写顺序尝试。Hugging Face 默认使用 `https://hf-mirror.com`。Ollama 镜像用于 Registry 下载，搜索使用官网。ModelScope 使用原站。
- **代理**。可配置 `http://127.0.0.1:7890` 等 HTTP(S) 代理。关闭开关时会保留地址，走系统网络设置。
- **本地数据**。可用 `TDM_HOME` 隔离测试环境的队列和设置。Linux 的系统托盘图标依赖桌面环境提供托盘，例如 GNOME 的 AppIndicator 扩展。

## 开发与构建

桌面端使用 Electron、HTML5 和 Tailwind CSS，终端界面使用 Textual。Nuitka 将 Python 下载引擎和 `tdm` 打包成单文件，桌面安装包包含同一个可执行文件。

从源码运行需要 Python 3.11+ 和 Node.js 22.12+。

```bash
python -m pip install .
npm ci --prefix desktop
npm --prefix desktop start
```

在另一个终端运行 `tdm` 可打开 TUI。使用 `python -m unittest discover -s tests -v` 和 `npm --prefix desktop test` 运行测试。

构建安装包前，在同一 Python 环境安装 `packaging/requirements.txt`。Linux 使用 C 编译器和 Python 开发头文件，执行 `bash packaging/linux.sh`。Windows 使用 Visual Studio C++ 工具和 Inno Setup 6，执行 `packaging/windows.ps1`。macOS 使用 Xcode Command Line Tools，执行 `bash packaging/macos.sh`。推送 `vX.Y.Z` 标签会触发多平台构建和发布。[设计记录](docs/design.md) · [构建工作流](.github/workflows/packages.yml)

## 参与贡献

欢迎报告可复现的问题或提出改进。提交问题时请附上 Tandem 版本、操作系统、来源和复现步骤。[问题反馈](https://github.com/suofang/Tandem/issues) · [版本发布](https://github.com/suofang/Tandem/releases)

## 许可证

Tandem 使用 Apache License 2.0。下载的模型与数据集遵循各站点及作者的条款。[许可证全文](LICENSE)
