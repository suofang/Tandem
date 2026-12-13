"""Resumable HTTP downloads with an atomic final rename."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .network import Network


class Paused(Exception):
    pass


def safe_path(root, relative):
    parts = relative.split("/")
    for part in parts:
        stem = part.split(".")[0].upper()
        if (part in ("", ".", "..") or part.endswith((".", " "))
                or part.lower().endswith((".tdm-part", ".tdm-meta", ".tdm-meta-tmp"))
                or re.search(r'[\\:<>"|?*\x00-\x1f]', part)
                or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", stem)):
            raise ValueError(f"Invalid download path: {relative}")
    root = root.resolve()
    destination = root.joinpath(*PurePosixPath(relative).parts)
    if not destination.resolve().is_relative_to(root):
        raise ValueError(f"Download path escapes output directory: {relative}")
    return destination


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def partial_paths(destination):
    return tuple(destination.with_name(destination.name + suffix)
                 for suffix in (".tdm-part", ".tdm-meta", ".tdm-meta-tmp"))


def download(asset, destination, network=None, progress=lambda *_: None, active=lambda: True):
    network = network or Network()
    destination.parent.mkdir(parents=True, exist_ok=True)
    part, metadata, staging = partial_paths(destination)
    for path in (destination, part, metadata, staging):
        if path.is_symlink():
            raise ValueError(f"Refusing to write through a symbolic link: {path.name}")

    def complete(candidate):
        if asset.size is not None and candidate.stat().st_size != asset.size:
            return False
        if asset.sha256:
            return digest(candidate).lower() == asset.sha256.lower()
        return asset.size is not None

    if destination.exists():
        if complete(destination):
            size = destination.stat().st_size
            progress(size, size)
            return
        raise FileExistsError(f"Existing file differs or cannot be verified: {destination}")

    previous = json.loads(metadata.read_text(encoding="utf-8")) if metadata.exists() else {}
    if (part.exists() and (asset.sha256 or previous.get("url") == asset.url) and complete(part)):
        if not active():
            raise Paused()
        os.replace(part, destination)
        metadata.unlink(missing_ok=True)
        progress(destination.stat().st_size, destination.stat().st_size)
        return

    offset = part.stat().st_size if part.exists() else 0
    if (previous and previous.get("url") != asset.url) or (
            offset and not asset.sha256 and not previous.get("validator")):
        offset = 0
    if asset.size is not None and offset >= asset.size:
        offset = 0
    if not active():
        raise Paused()
    headers = {}
    if offset:
        headers["Range"] = f"bytes={offset}-"
        if previous.get("validator"):
            headers["If-Range"] = previous["validator"]
    try:
        response, target = network.open(asset.url, headers)
    except HTTPError as error:
        if error.code != 416 or not offset:
            raise
        error.close()
        offset = 0
        response, target = network.open(asset.url)
    def validator_for(headers):
        etag = headers.get("ETag", "")
        return etag if etag and not etag.startswith("W/") else headers.get("Last-Modified", "")

    if offset and response.status == 206 and not asset.sha256:
        validator = validator_for(response.headers)
        if (previous.get("origin") != urlsplit(target).netloc
                or (validator and validator != previous.get("validator"))):
            response.close()
            offset = 0
            response, target = network.open(asset.url)
    with response:
        if response.status == 206:
            value = response.headers.get("Content-Range", "")
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", value)
            if not match or int(match[1]) != offset or int(match[2]) + 1 != int(match[3]):
                raise OSError(f"Unexpected Content-Range: {value}")
            total = int(match[3])
        elif response.status == 200:
            offset = 0
            length = response.headers.get("Content-Length")
            total = int(length) if length is not None else asset.size
        else:
            raise OSError(f"Unexpected download response: HTTP {response.status}")
        if asset.size is not None and total is not None and asset.size != total:
            raise OSError(f"Expected {asset.size} bytes, server advertised {total}")
        validator = validator_for(response.headers)
        with part.open("ab" if offset else "wb") as output:
            staging.write_text(json.dumps({"url": asset.url, "validator": validator,
                                           "origin": urlsplit(target).netloc}), encoding="utf-8")
            os.replace(staging, metadata)
            progress(offset, total)
            while True:
                if not active():
                    raise Paused()
                block = response.read1(256 * 1024)
                if not block:
                    break
                output.write(block)
                offset += len(block)
                progress(offset, total)
            output.flush()
            os.fsync(output.fileno())

    if total is not None and offset != total:
        raise OSError(f"Received {offset} of {total} bytes")
    if asset.sha256 and digest(part).lower() != asset.sha256.lower():
        part.unlink()
        metadata.unlink(missing_ok=True)
        raise OSError("SHA-256 mismatch")
    if not active():
        raise Paused()
    if destination.exists():
        raise FileExistsError(destination)
    os.replace(part, destination)
    metadata.unlink(missing_ok=True)
    progress(offset, total)
