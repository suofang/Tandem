"""HTTP transport and per-origin routing."""

import json
import locale
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import (HTTPRedirectHandler, ProxyHandler, Request, build_opener,
                            proxy_bypass)

from . import __version__
from .credentials import TOKEN_VARIABLES
from .i18n import DEFAULT_LANGUAGE

DEFAULTS = {
    "language": DEFAULT_LANGUAGE,
    "desktop_theme": "lively",
    "region": "auto",
    "proxy": "",
    "proxy_enabled": False,
    "hf_mirror": "https://hf-mirror.com",
    "civitai_mirror": "",
    "ollama_mirror": "",
    "workers": 4,
    "destination": str(Path.home() / "Downloads" / "Tandem"),
}
ORIGINS = {"huggingface.co": ("hf_mirror", "hf"),
           "civitai.com": ("civitai_mirror", "civitai"),
           "registry.ollama.ai": ("ollama_mirror", ""),
           "modelscope.cn": ("", "ms"),
           "www.modelscope.cn": ("", "ms"),
           "www.kaggle.com": ("", "kaggle")}
DOMESTIC = {"modelscope.cn", "www.modelscope.cn", "hf-mirror.com"}
RETRIABLE = {408, 425, 429, 500, 502, 503, 504}


def china_environment():
    zone = os.environ.get("TZ", "")
    if not zone:
        try:
            zone = str(Path("/etc/localtime").resolve())
            if Path("/etc/timezone").is_file():
                zone += " " + Path("/etc/timezone").read_text().strip()
        except OSError:
            pass
    loc = locale.getlocale()[0] or ""
    hints = " ".join([zone, loc, *(os.environ.get(key, "") for key in
                                    ("LC_ALL", "LC_CTYPE", "LANG"))])
    return bool(re.search(r"Asia/(?:Shanghai|Chongqing|Harbin|Urumqi)|\b(?:zh[-_]CN|Chinese_China)\b",
                          hints, re.I))


def validate_endpoint(value, proxy=False):
    if not value:
        return
    parsed = urlsplit(value)
    schemes = {"http", "https"} if proxy else {"https"}
    if (parsed.scheme not in schemes or not parsed.hostname or parsed.query or parsed.fragment
            or any(char.isspace() or char == "," for char in (parsed.hostname or ""))
            or parsed.path not in ("", "/") or (not proxy and parsed.username is not None)):
        raise ValueError("Use a complete HTTPS mirror origin or HTTP(S) proxy address.")
    _ = parsed.port


def mirror_endpoints(value):
    mirrors = dict.fromkeys(part.strip() for part in value.split(",") if part.strip())
    for mirror in mirrors:
        validate_endpoint(mirror)
    return dict.fromkeys(mirror.rstrip("/") for mirror in mirrors)


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if new.scheme not in ("http", "https") or (old.scheme == "https" and new.scheme != "https"):
            raise URLError("Unsafe redirect refused")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected:
            token = req.get_header("Authorization")
            redirected.remove_header("Authorization")
            if token and old.scheme == new.scheme == "https" and old.netloc == new.netloc:
                redirected.add_unredirected_header("Authorization", token)
        return redirected


class Network:
    def __init__(self, settings=None, credentials=None):
        options = DEFAULTS | (settings or {})
        self.options = options
        self.credentials = credentials
        self.domestic = options["region"] == "cn" or (options["region"] == "auto" and china_environment())
        self.default = build_opener(SafeRedirect())
        proxy = options["proxy"]
        enabled = (settings or {}).get("proxy_enabled", bool(proxy))
        self.proxied = (build_opener(ProxyHandler({"http": proxy, "https": proxy}), SafeRedirect())
                        if enabled and proxy else None)

    def routes(self, url):
        parsed = urlsplit(url)
        host = parsed.hostname
        mirror_key, source = ORIGINS.get(host, ("", ""))
        token = ""
        if source and parsed.scheme == "https" and parsed.port in (None, 443) and parsed.username is None:
            token = (self.credentials.token(source) if self.credentials is not None
                     else os.environ.get(TOKEN_VARIABLES[source], ""))
        if self.domestic and mirror_key and not token:
            for mirror in mirror_endpoints(self.options[mirror_key]):
                origin = urlsplit(mirror)
                if origin.netloc.lower() != parsed.netloc.lower():
                    yield self.default, urlunsplit((origin.scheme, origin.netloc, parsed.path, parsed.query, "")), ""
        if self.proxied and host not in DOMESTIC and not proxy_bypass(host):
            yield self.proxied, url, token
        yield self.default, url, token

    def open(self, url, headers=None, data=None, method=None):
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("Only HTTP(S) downloads are supported.")
        last = None
        for opener, target, token in self.routes(url):
            req = Request(target, data=data, method=method, headers={
                "User-Agent": f"Tandem/{__version__}", "Accept-Encoding": "identity", **(headers or {}),
            })
            if token:
                req.add_unredirected_header("Authorization", f"Bearer {token}")
            try:
                return opener.open(req, timeout=20), target
            except HTTPError as error:
                last = error
                if target == url and error.code not in RETRIABLE | {403}:
                    raise
                error.close()
            except (OSError, URLError) as error:
                last = error
        raise last

    def json(self, url, payload=None, method=None):
        data = json.dumps(payload).encode() if payload is not None else None
        response, _ = self.open(url, {"Content-Type": "application/json"}, data, method)
        with response:
            return json.load(response), response.headers

    def text(self, url):
        response, _ = self.open(url)
        with response:
            return response.read().decode("utf-8")
