import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request

from tandem.credentials import CredentialVault
from tandem.desktop_api import DesktopSession
from tandem.network import Network, SafeRedirect
from tandem.store import Store


class MemoryKeyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, account):
        return self.values.get((service, account))

    def set_password(self, service, account, password):
        self.values[service, account] = password

    def delete_password(self, service, account):
        del self.values[service, account]


class CredentialTests(unittest.TestCase):
    def test_saved_token_is_shared_and_never_returned_by_settings_or_auth(self):
        with tempfile.TemporaryDirectory() as tmp, patch("tandem.credentials._system_backend", return_value=MemoryKeyring()), \
                patch.dict("os.environ", {"HF_TOKEN": ""}):
            store = Store(Path(tmp))
            session = DesktopSession(store)
            reply = session.call("auth_set", {"source": "hf", "token": "fake-value"})
            self.assertEqual(reply, "saved")
            self.assertNotIn("fake-value", json.dumps(session.call("settings", {})))
            self.assertEqual(session.call("auth_status", {})["hf"], "saved")
            self.assertEqual(CredentialVault(store.home).token("hf"), "fake-value")
            self.assertEqual(session.call("auth_remove", {"source": "hf"}), "missing")
            self.assertEqual(CredentialVault(store.home).token("hf"), "")

    def test_credential_storage_failure_leaves_public_requests_available(self):
        with tempfile.TemporaryDirectory() as tmp, patch("tandem.credentials._system_backend", side_effect=ImportError), \
                patch.dict("os.environ", {"HF_TOKEN": ""}):
            vault = CredentialVault(Path(tmp))
            self.assertEqual(vault.status("hf"), "unavailable")
            self.assertEqual(vault.token("hf"), "")
            with self.assertRaisesRegex(OSError, "HF_TOKEN"):
                vault.set("hf", "fake-value")

    def test_site_tokens_skip_mirrors_and_use_only_trusted_https(self):
        with tempfile.TemporaryDirectory() as tmp, patch("tandem.credentials._system_backend", return_value=MemoryKeyring()), \
                patch.dict("os.environ", {"HF_TOKEN": ""}):
            vault = CredentialVault(Path(tmp))
            vault.set("hf", "saved-token")
            network = Network({"region": "cn", "hf_mirror": "https://mirror.example"}, vault)
            routes = list(network.routes("https://huggingface.co/api/models"))
            self.assertEqual([(url, token) for _, url, token in routes],
                             [("https://huggingface.co/api/models", "saved-token")])
            for url in ("http://huggingface.co/file", "https://huggingface.co:8443/file",
                        "https://huggingface.co.attacker.example/file", "https://mirror.example/file"):
                self.assertTrue(all(not token for _, _, token in network.routes(url)))
            with patch.dict("os.environ", {"HF_TOKEN": "env-token"}):
                self.assertEqual(vault.status("hf"), "environment_saved")
                self.assertEqual(list(network.routes("https://huggingface.co/file"))[0][2], "env-token")

    def test_redirect_preserves_auth_on_same_origin_only(self):
        redirect = SafeRedirect()
        req = Request("https://huggingface.co/start")
        req.add_unredirected_header("Authorization", "Bearer fake-token")
        same = redirect.redirect_request(req, None, 302, "Found", {}, "https://huggingface.co/next")
        other = redirect.redirect_request(req, None, 302, "Found", {}, "https://cdn.example.net/asset")
        self.assertEqual(same.get_header("Authorization"), "Bearer fake-token")
        self.assertIsNone(other.get_header("Authorization"))
