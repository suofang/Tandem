"""Source adapters for public model and dataset catalogs."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from html.parser import HTMLParser
import re
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from .network import Network


SOURCES = {"hf": "Hugging Face", "civitai": "Civitai", "ms": "ModelScope",
           "ollama": "Ollama", "kaggle": "Kaggle"}
CAPABILITIES = {"hf": {"model", "dataset"}, "ms": {"model", "dataset"},
                "civitai": {"model"}, "ollama": {"model"}, "kaggle": {"dataset"}}
HOST_SOURCES = {"huggingface.co": "hf", "hf-mirror.com": "hf", "civitai.com": "civitai",
                "modelscope.cn": "ms", "www.modelscope.cn": "ms", "ollama.com": "ollama",
                "www.kaggle.com": "kaggle", "kaggle.com": "kaggle"}
HF = "https://huggingface.co"
MS = "https://modelscope.cn"
CIVITAI = "https://civitai.com"
KAGGLE = "https://www.kaggle.com"
REGISTRY = "https://registry.ollama.ai"
REPO_ID = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


@dataclass(frozen=True)
class Asset:
    path: str
    url: str
    size: int | None = None
    sha256: str = ""


@dataclass(frozen=True)
class Ref:
    source: str
    kind: str
    name: str
    revision: str = ""
    path: str = ""
    exact_file: bool = False


@dataclass(frozen=True)
class Result:
    source: str
    kind: str
    name: str
    title: str
    url: str
    description: str = ""


def identify(raw, source="", kind="", revision=""):
    value = raw.strip()
    if not value:
        raise ValueError("Enter a model, dataset name or URL.")
    path = ""
    exact_file = False
    if "://" in value:
        url = urlsplit(value)
        host_source = HOST_SOURCES.get(url.hostname)
        if url.scheme not in ("https", "http") or not host_source or (source and source != host_source):
            raise ValueError("The URL does not match a supported source.")
        source = host_source
        parts = [unquote(part) for part in url.path.strip("/").split("/")]
        if source == "ollama":
            if parts[:1] == ["library"]:
                parts = parts[1:]
            value = "/".join(parts)
        elif source == "civitai":
            if parts[:1] != ["models"] or len(parts) < 2:
                raise ValueError("Use a Civitai model page or a numeric model ID.")
            value = parts[1]
            revision = revision or parse_qs(url.query).get("modelVersionId", [""])[0]
        else:
            url_kind = "dataset" if parts[:1] == ["datasets"] else "model"
            if parts[:1] in (["models"], ["datasets"]):
                parts = parts[1:]
            if len(parts) < 2 or (kind and kind != url_kind):
                raise ValueError("The URL must point to a repository of the selected type.")
            kind = url_kind
            value = "/".join(parts[:2])
            if len(parts) >= 4 and parts[2] in {"tree", "blob", "resolve", "file", "files"}:
                exact_file = parts[2] in {"blob", "resolve", "file"}
                revision = revision or parts[3]
                path = "/".join(parts[4:])
            elif source == "kaggle" and len(parts) > 3 and parts[2] == "versions":
                revision = revision or parts[3]
    else:
        prefix, sep, name = value.partition(":")
        if sep and prefix.lower() in SOURCES:
            if source and source != prefix.lower():
                raise ValueError("The name prefix does not match the selected source.")
            source, value = prefix.lower(), name
    if not source:
        source = "civitai" if value.isdecimal() else "hf" if "/" in value or kind == "dataset" else "ollama"
    if source not in SOURCES:
        raise ValueError(f"Unknown source: {source}")
    kind = kind or ("dataset" if source == "kaggle" else "model")
    if kind not in CAPABILITIES[source]:
        raise ValueError(f"{SOURCES[source]} does not provide {kind} search and downloads.")
    if source == "ollama":
        value, _, tag = value.partition(":")
        revision = revision or tag
    if (not value or any(part in (".", "..") for part in value.split("/"))
            or revision in (".", "..") or any(ord(char) < 32 for char in revision)):
        raise ValueError("Invalid model, dataset or revision.")
    return Ref(source, kind, value, revision, path, exact_file)


def task_source_page(source, repo, download_url):
    """Build the public catalog page, including for tasks saved before this action existed."""
    segments = repo.split("/")
    name = "/".join(quote(part, safe="") for part in segments
                    if part and part not in {".", ".."})
    dataset = source in {"hf", "ms"} and urlsplit(download_url).path.startswith("/datasets/")
    if source == "hf":
        prefix = "datasets/" if dataset else ""
        return f"{HF}/{prefix}{name}"
    if source == "ms":
        return f"{MS}/{'datasets' if dataset else 'models'}/{name}"
    if source == "civitai":
        return f"{CIVITAI}/models/{name}" if repo.isdecimal() else query(f"{CIVITAI}/search/models", query=repo)
    if source == "kaggle":
        return f"{KAGGLE}/datasets/{name}"
    if source == "ollama":
        return f"https://ollama.com/{name if '/' in name else 'library/' + name}"
    return ""


def glob_pattern(pattern):
    """Translate simple repository path wildcards to the resolver's regex."""
    def segment(value):
        return "".join({"*": "[^/]*", "?": "[^/]"}.get(char, re.escape(char)) for char in value)

    pattern = pattern.strip()
    if not pattern:
        return ""
    if "/" not in pattern:
        return r"(?:^|/)" + segment(pattern) + r"\Z"
    parts = pattern.split("/")
    pieces = []
    for index, part in enumerate(parts):
        if part == "**":
            pieces.append(".*" if index == len(parts) - 1 else "(?:[^/]+/)*")
        else:
            pieces.append(segment(part) + ("/" if index < len(parts) - 1 else ""))
    return r"\A" + "".join(pieces) + r"\Z"


def filter_assets(assets, pattern, path="", exact_file=False):
    regex = re.compile(pattern) if pattern else None
    return [asset for asset in assets
            if (not path or asset.path == path or (not exact_file and asset.path.startswith(path + "/")))
            and (not regex or regex.search(asset.path))]


def query(url, **fields):
    return f"{url}?{urlencode(fields)}"


def ms_data(payload):
    if payload.get("Code") != 200:
        raise ValueError(payload.get("Message") or "ModelScope request failed.")
    return payload["Data"]


class OllamaLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        href = attrs.get("href", "")
        if (tag == "a" and "group grid" in attrs.get("class", "")
                and re.fullmatch(r"/[\w.-]+/[\w.-]+", href)):
            name = href.removeprefix("/").removeprefix("library/")
            if name not in self.names:
                self.names.append(name)


class Catalog:
    def __init__(self, network=None):
        self.net = network or Network()

    def search(self, text, source="", kind="", limit=20):
        names = [source] if source else list(SOURCES)
        requests = [(name, item_kind) for name in names
                    for item_kind in ([kind] if kind else ("model", "dataset"))
                    if item_kind in CAPABILITIES[name]]
        if not requests:
            return [], {}
        results, errors = {}, {}
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            futures = {pool.submit(self.search_source, name, text, item_kind, limit): (name, item_kind)
                       for name, item_kind in requests}
            for future in as_completed(futures):
                name, item_kind = futures[future]
                try:
                    results[name, item_kind] = future.result()
                except Exception as error:
                    errors.setdefault(name, []).append(f"{item_kind}: {error}")
        return ([row for entry in requests for row in results.get(entry, [])],
                {name: " · ".join(messages) for name, messages in errors.items()})

    def search_source(self, source, text, kind="", limit=20):
        if kind and kind not in CAPABILITIES[source]:
            return []
        if source == "hf":
            rows = []
            for item_kind in ([kind] if kind else ("model", "dataset")):
                endpoint = item_kind + "s"
                data, _ = self.net.json(query(f"{HF}/api/{endpoint}", search=text, limit=limit))
                prefix = "datasets/" if item_kind == "dataset" else ""
                rows.extend(Result(source, item_kind, item["id"], item["id"], f"{HF}/{prefix}{item['id']}")
                            for item in data)
            return rows
        if source == "ms":
            rows = []
            if kind != "dataset":
                payload, _ = self.net.json(f"{MS}/api/v1/dolphin/models",
                                           {"Name": text, "PageNumber": 1, "PageSize": limit}, "PUT")
                model_data = ms_data(payload)["Model"]
                items = model_data["Models"] if isinstance(model_data, dict) else model_data
                for item in items:
                    repo = f"{item['Path']}/{item['Name']}"
                    rows.append(Result(source, "model", repo, item["Name"], f"{MS}/models/{repo}",
                                       item.get("ChineseName") or item.get("Description") or ""))
            if kind != "model":
                payload, _ = self.net.json(query(f"{MS}/api/v1/dolphin/datasets", Query=text,
                                                 PageNumber=1, PageSize=limit))
                for item in ms_data(payload):
                    repo = f"{item['Namespace']}/{item['Name']}"
                    rows.append(Result(source, "dataset", repo, item["Name"], f"{MS}/datasets/{repo}",
                                       item.get("ChineseName") or item.get("Description") or ""))
            return rows
        if source == "civitai":
            payload, _ = self.net.json(query(f"{CIVITAI}/api/v1/models", query=text, limit=min(limit, 100),
                                             nsfw="false"))
            return [Result(source, "model", str(item["id"]), item["name"], f"{CIVITAI}/models/{item['id']}",
                           item.get("type") or "") for item in payload["items"]]
        if source == "ollama":
            parser = OllamaLinks()
            parser.feed(self.net.text(query("https://ollama.com/search", q=text)))
            return [Result(source, "model", name, name, f"https://ollama.com/"
                           f"{name if '/' in name else 'library/' + name}") for name in parser.names[:limit]]
        payload, _ = self.net.json(query(f"{KAGGLE}/api/v1/datasets/list", search=text, page=1))
        return [Result(source, "dataset", item["ref"], item.get("title") or item["ref"],
                       f"{KAGGLE}/datasets/{item['ref']}", item.get("licenseName") or "")
                for item in payload[:limit]]

    def resolve(self, ref, pattern=""):
        if pattern:
            re.compile(pattern)
        resolver = getattr(self, f"_resolve_{ref.source}")
        if ref.source == "civitai" and not ref.name.isdecimal():
            matches = self.search_source("civitai", ref.name, "model", 30)
            exact = [row for row in matches if row.title.casefold() == ref.name.casefold()]
            if len(exact) != 1:
                raise ValueError("Use the Civitai model ID or URL when the name has no unique exact match.")
            ref = Ref(ref.source, ref.kind, exact[0].name, ref.revision, ref.path, ref.exact_file)
        assets = filter_assets(resolver(ref), pattern, ref.path, ref.exact_file)
        if not assets:
            raise ValueError("No downloadable files matched.")
        return assets

    def _resolve_hf(self, ref):
        if not REPO_ID.fullmatch(ref.name):
            raise ValueError("Use a Hugging Face namespace/repository ID.")
        endpoint = "datasets" if ref.kind == "dataset" else "models"
        revision = quote(ref.revision or "main", safe="")
        meta, _ = self.net.json(f"{HF}/api/{endpoint}/{ref.name}/revision/{revision}")
        commit = quote(meta["sha"], safe="")
        next_url = query(f"{HF}/api/{endpoint}/{ref.name}/tree/{commit}", recursive="true", expand="false")
        prefix = "datasets/" if ref.kind == "dataset" else ""
        assets = []
        while next_url:
            rows, headers = self.net.json(next_url)
            assets.extend(Asset(row["path"], f"{HF}/{prefix}{ref.name}/resolve/{commit}/{quote(row['path'])}",
                                row.get("size"), (row.get("lfs") or {}).get("oid", ""))
                          for row in rows if row["type"] == "file")
            match = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link", ""))
            next_url = match[1] if match else ""
            if next_url and urlsplit(next_url).hostname != "huggingface.co":
                raise ValueError("Unexpected Hugging Face pagination host.")
        return assets

    def _resolve_ms(self, ref):
        if not REPO_ID.fullmatch(ref.name):
            raise ValueError("Use a ModelScope namespace/repository ID.")
        endpoint = "datasets" if ref.kind == "dataset" else "models"
        route = "tree" if ref.kind == "dataset" else "files"
        revision = ref.revision or "master"
        url = f"{MS}/api/v1/{endpoint}/{ref.name}/repo/{route}"
        root = ref.path.rpartition("/")[0] if ref.exact_file else ref.path
        options = {"Revision": revision, "Recursive": str(not ref.exact_file).lower(), "PageSize": 500}
        if root:
            options["Root"] = root
        page = 1
        processed = 0
        assets = []
        while True:
            payload, _ = self.net.json(query(url, **options, PageNumber=page))
            data = ms_data(payload)
            rows = data["Files"] or []
            assets.extend(Asset(row["Path"], f"{MS}/{endpoint}/{ref.name}/resolve/"
                                f"{quote(revision, safe='')}/{quote(row['Path'])}", row.get("Size"),
                                row.get("Sha256") or "") for row in rows if row["Type"] == "blob")
            processed += len(rows)
            if not rows or processed >= (data.get("TotalCount") or processed):
                return assets
            page += 1

    def _resolve_civitai(self, ref):
        if ref.revision:
            if not ref.revision.isdecimal():
                raise ValueError("The Civitai version ID must be numeric.")
            version, _ = self.net.json(f"{CIVITAI}/api/v1/model-versions/{ref.revision}")
            if version.get("modelId") is not None and str(version["modelId"]) != ref.name:
                raise ValueError("This version does not belong to the selected Civitai model.")
        else:
            model, _ = self.net.json(f"{CIVITAI}/api/v1/models/{ref.name}")
            versions = model.get("modelVersions") or []
            if not versions:
                raise ValueError("No downloadable Civitai model version.")
            version = versions[0]
        return [Asset(row["name"], row["downloadUrl"], None, (row.get("hashes") or {}).get("SHA256", ""))
                for row in version.get("files", []) if row.get("downloadUrl")]

    def _resolve_ollama(self, ref):
        name = ref.name if "/" in ref.name else "library/" + ref.name
        tag = ref.revision or "latest"
        if not REPO_ID.fullmatch(name) or not re.fullmatch(r"[\w.-]+", tag, re.ASCII):
            raise ValueError("Invalid Ollama model name or tag.")
        base = f"{REGISTRY}/v2/{name}"
        manifest_url = f"{base}/manifests/{tag}"
        manifest, headers = self.net.json(manifest_url)
        files = {}
        for layer in [manifest["config"], *manifest["layers"]]:
            digest = layer["digest"]
            if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
                raise ValueError(f"Unsupported Ollama digest: {digest}")
            files[digest] = Asset("blobs/" + digest.replace(":", "-"), f"{base}/blobs/{digest}",
                                  layer["size"], digest.split(":")[1])
        manifest_hash = headers.get("Docker-Content-Digest", "").removeprefix("sha256:")
        return [*files.values(), Asset(f"manifests/registry.ollama.ai/{name}/{tag}", manifest_url,
                                       sha256=manifest_hash)]

    def _resolve_kaggle(self, ref):
        if not REPO_ID.fullmatch(ref.name) or (ref.revision and not ref.revision.isdecimal()):
            raise ValueError("Use a Kaggle owner/dataset ID and an optional numeric version.")
        if ref.revision:
            revision = ref.revision
        else:
            meta, _ = self.net.json(f"{KAGGLE}/api/v1/datasets/view/{ref.name}")
            revision = str(meta["currentVersionNumber"])
        files = []
        token = ""
        while True:
            rows, _ = self.net.json(query(f"{KAGGLE}/api/v1/datasets/list/{ref.name}",
                                           datasetVersionNumber=revision, pageToken=token))
            for row in rows["datasetFiles"]:
                name = row["name"]
                url = query(f"{KAGGLE}/api/v1/datasets/download/{ref.name}/{quote(name)}",
                            datasetVersionNumber=revision)
                files.append(Asset(name, url, row.get("totalBytes") or None))
            token = rows.get("nextPageToken")
            if not token:
                return files
