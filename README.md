# Tandem

面向 AI 科研、学习与 ComfyUI 用户的模型和数据集下载管理器。Tandem 桌面应用与 `tdm` 命令行共用本机下载队列。

## 快速开始

在 Linux 上安装 [GitHub Releases](https://github.com/suofang/Tandem/releases) 中的 `.deb` 后，从应用菜单打开 **Tandem**，或运行 `tdm gui`。安装包面向构建平台的 Linux 发行版及更新版本。Windows 和 macOS 可用对应平台的脚本构建安装包。

从源码启动需要 Python 3.11+ 和 Tk。Debian/Ubuntu 上使用系统 Python 时，可安装 `python3-tk` 和中文字幕所需的 `fonts-noto-cjk`。

```bash
python -m pip install .
tdm gui
```

### 命令行

```bash
tdm search qwen --source hf --kind model
tdm search iris --kind dataset --json
tdm files 'https://huggingface.co/datasets/stanfordnlp/imdb/tree/main/plain_text'
tdm download stanfordnlp/imdb --source hf --kind dataset --filter '\.parquet$' -o ./datasets
tdm download 'https://civitai.com/models/4201?modelVersionId=130072' --filter '\.safetensors$'
tdm download ollama:tinyllama:latest -o ./ollama-models
tdm status --follow
tdm history
tdm pause 1
tdm resume 1
tdm settings --set workers=6
```

`files` 用于预览，`download --wait` 等待传输结束。空路径正则会匹配全部文件。搜索页可打开原始页面，直接下载区可粘贴名称或 URL。文件预览窗口可指定版本、路径正则和保存目录，也可手工选择文件。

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

### 网络

- `auto` 根据本机地区和时区选择策略。`cn` 强制优先使用已配置的镜像，`global` 使用代理配置或原站。
- Hugging Face 默认配置公开镜像 `https://hf-mirror.com`，可在设置中覆盖。ModelScope 使用原站。Civitai 和 Ollama 的兼容镜像地址由用户配置，代理可覆盖其余外部访问。Ollama 镜像用于 Registry，目录检索使用 Ollama 官网。
- 受限资源可按站点配置进程环境变量 `HF_TOKEN`、`CIVITAI_TOKEN`、`MODELSCOPE_API_TOKEN` 或 `KAGGLE_API_TOKEN`。设置来源令牌后，相应请求通过原站或代理，令牌不会传给镜像。工作进程启动时继承环境变量。
- `tdm settings --set region=cn --set proxy=http://127.0.0.1:7890`。镜像和代理都是可选配置。

独立后台线程池并行下载多个文件。中断后保留 `.tdm-part`，在服务支持 Range 且资源身份可确认时续传。可用的文件长度和 SHA-256 用于校验。使用 `TDM_HOME` 可以隔离队列和设置。不同版本如果指向已占用的目录，可用不同的输出目录分别保存。

## 开发与构建

```bash
python -m unittest discover -s tests -v
python -m pip install -r packaging/requirements.txt
```

- Linux amd64 等构建架构：`bash packaging/linux.sh`，生成 `.deb` 和独立命令。构建机的 glibc 版本决定安装包的最低依赖。
- Windows x64：安装 Inno Setup 6，运行 `powershell -ExecutionPolicy Bypass -File packaging/windows.ps1`，生成安装程序。
- macOS：在相应架构上运行 `bash packaging/macos.sh`，生成 `.pkg`。面向外部发布时需要签名和公证。
- 推送 `vX.Y.Z` 标签后，GitHub Actions 分别构建 Linux、Windows、macOS 安装包，全部成功后发布到对应 GitHub Release。下载页同时提供 SHA-256 校验文件。
- 发布前在 `pyproject.toml` 和 `tandem/__init__.py` 更新版本号，并运行测试。

  ```bash
  git tag -a v0.1.0 -m 'Tandem 0.1.0'
  git push origin v0.1.0
  ```

选型与开发计划见 [设计记录](docs/design.md)。

## 0.1.0 范围

真实小文件下载验证覆盖 Hugging Face、ModelScope 模型和数据集、Kaggle、Ollama。Civitai 适配器通过本地固件测试，本次运行环境的真实 API 请求返回 HTTP 403。已经构建 Linux 安装包。Windows 与 macOS 使用各自的构建脚本，尚待对应平台实测。
