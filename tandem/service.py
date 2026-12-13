"""Use cases shared by the desktop and terminal clients."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .credentials import CredentialVault
from .network import Network
from .sources import CAPABILITIES, HOST_SOURCES, Catalog, identify
from .transfer import safe_path
from .worker import start_worker


def catalog_for(store):
    return Catalog(Network(store.settings(), CredentialVault(store.home)))


def resolve_input(catalog, text, source="", kind="", revision="", pattern=""):
    text = text.strip()
    explicit = source or text.partition(":")[0].lower() in CAPABILITIES or urlsplit(text).hostname in HOST_SOURCES
    ref = identify(text, source, kind, revision)
    if ref.source in {"hf", "ms", "kaggle"} and "/" not in ref.name:
        return resolve_short_name(catalog, ref, ref.source if explicit else "", kind, pattern)
    if ref.source == "civitai" and not ref.name.isdecimal():
        return resolve_short_name(catalog, ref, ref.source, ref.kind, pattern)
    if not explicit and ref.source == "ollama" and not ref.revision:
        try:
            return ref, catalog.resolve(ref, pattern)
        except HTTPError as error:
            if error.code != 404:
                raise
        except ValueError as error:
            if str(error) != "Invalid Ollama model name or tag.":
                raise
        return resolve_short_name(catalog, ref, "", kind, pattern)
    if explicit:
        kinds = [ref.kind]
        if not kind and "://" not in text and ref.source in {"hf", "ms"}:
            kinds.append("dataset")
        for item_kind in kinds:
            try:
                candidate = replace(ref, kind=item_kind)
                return candidate, catalog.resolve(candidate, pattern)
            except HTTPError as error:
                if error.code != 404 or item_kind == kinds[-1]:
                    raise
    if "/" not in ref.name or ref.source != "hf":
        return ref, catalog.resolve(ref, pattern)

    candidates = [replace(ref, source=item_source, kind=item_kind)
                  for item_source in ("hf", "ms", "kaggle")
                  for item_kind in ([kind] if kind else ("model", "dataset"))
                  if item_kind in CAPABILITIES[item_source]]

    def attempt(candidate):
        try:
            return candidate, catalog.resolve(candidate, pattern)
        except HTTPError as error:
            if error.code not in {401, 403, 404}:
                raise
            return None
        except ValueError as error:
            if str(error) == "No downloadable files matched.":
                return None
            raise

    with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
        futures = [pool.submit(attempt, candidate) for candidate in candidates]
        failures = []
        for future in futures:
            try:
                result = future.result()
            except (OSError, ValueError) as error:
                failures.append(str(error))
            else:
                if result:
                    return result
    detail = f" ({failures[0]})" if failures else ""
    raise ValueError(f"No matching repository. Select the source or paste the repository URL{detail}.")


def resolve_short_name(catalog, ref, source, kind, pattern):
    results, errors = catalog.search(ref.name, source, kind, 30)
    needle = ref.name.casefold()
    matches = [row for row in results if needle in {row.title.casefold(),
                row.name.rsplit("/", 1)[-1].casefold()}]
    if len(matches) != 1:
        detail = f" ({next(iter(errors.values()))})" if errors and not matches else ""
        raise ValueError(f"No unique exact name match. Use a repository ID or a source URL{detail}.")
    match = matches[0]
    resolved = replace(ref, source=match.source, kind=match.kind, name=match.name)
    return resolved, catalog.resolve(resolved, pattern)


def enqueue(store, ref, assets, destination="", flat=False):
    folder = Path(destination or store.settings()["destination"]).expanduser().resolve()
    if ref.source != "ollama" and not flat:
        repo_name = ref.name if "/" in ref.name or ref.name.isdecimal() else ref.name.strip()
        if ref.source == "civitai" and not repo_name.isdecimal():
            repo_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in repo_name).strip(" ._") or "model"
        root = safe_path(folder, f"{ref.source}/{ref.kind}/{repo_name}")
    else:
        root = folder
    ids = store.enqueue(ref.source, ref.name, root, assets)
    start_worker(store)
    return ids


def size_text(size):
    if size is None:
        return "—"
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
