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

DEFAULTS = {
    "region": "auto",
    "proxy": "",
    "hf_mirror": "https://hf-mirror.com",
    "civitai_mirror": "",
    "ollama_mirror": "",
    "workers": 4,
    "destination": str(Path.home() / "Downloads" / "Tandem"),
}
ORIGINS = {"huggingface.co": ("hf_mirror", "HF_TOKEN"),
           "civitai.com": ("civitai_mirror", "CIVITAI_TOKEN"),
           "registry.ollama.ai": ("ollama_mirror", ""),
           "modelscope.cn": ("", "MODELSCOPE_API_TOKEN"),
           "www.modelscope.cn": ("", "MODELSCOPE_API_TOKEN"),
           "www.kaggle.com": ("", "KAGGLE_API_TOKEN")}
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
            or parsed.path not in ("", "/") or (not proxy and parsed.username is not None)):
        raise ValueError("Use a complete HTTPS mirror origin or HTTP(S) proxy address.")
    _ = parsed.port


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if new.scheme not in ("http", "https") or (old.scheme == "https" and new.scheme != "https"):
            raise URLError("Unsafe redirect refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Network:
    def __init__(self, settings=None):
        options = DEFAULTS | (settings or {})
        self.options = options
        self.domestic = options["region"] == "cn" or (options["region"] == "auto" and china_environment())
        self.default = build_opener(SafeRedirect())
        self.proxied = (build_opener(ProxyHandler({"http": options["proxy"], "https": options["proxy"]}),
                                     SafeRedirect()) if options["proxy"] else None)

    def routes(self, url):
        parsed = urlsplit(url)
        host = parsed.hostname
        mirror_key, token_key = ORIGINS.get(host, ("", ""))
        token = os.environ.get(token_key, "") if token_key else ""
        mirror = self.options.get(mirror_key, "")
        if self.domestic and mirror and not token:
            validate_endpoint(mirror)
            origin = urlsplit(mirror)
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
                "User-Agent": "Tandem/0.1", "Accept-Encoding": "identity", **(headers or {}),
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
