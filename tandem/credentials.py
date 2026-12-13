"""Access tokens stored by the operating system's credential service."""

import hashlib
import os
import sys

TOKEN_VARIABLES = {
    "hf": "HF_TOKEN",
    "civitai": "CIVITAI_TOKEN",
    "ms": "MODELSCOPE_API_TOKEN",
    "kaggle": "KAGGLE_API_TOKEN",
}


def _system_backend():
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
        return Keyring()
    if sys.platform.startswith("linux"):
        from keyring.backends.SecretService import Keyring
        return Keyring()
    raise OSError("No system credential store for this platform.")


class CredentialVault:
    def __init__(self, home):
        scope = hashlib.sha256(os.fsencode(home)).hexdigest()[:16]
        self.service = f"Tandem/{scope}"

    @staticmethod
    def _variable(source):
        if source not in TOKEN_VARIABLES:
            raise ValueError("This source does not support access tokens.")
        return TOKEN_VARIABLES[source]

    def _saved(self, source):
        return _system_backend().get_password(self.service, source) or ""

    def token(self, source):
        variable = self._variable(source)
        override = os.environ.get(variable, "")
        if override:
            return override
        try:
            return self._saved(source)
        except Exception:
            return ""

    def status(self, source):
        variable = self._variable(source)
        supplied = bool(os.environ.get(variable))
        try:
            saved = bool(self._saved(source))
        except Exception:
            return "environment" if supplied else "unavailable"
        if supplied:
            return "environment_saved" if saved else "environment"
        return "saved" if saved else "missing"

    def set(self, source, value):
        variable = self._variable(source)
        value = value.strip()
        if not value or any(ord(char) < 33 or ord(char) > 126 for char in value):
            raise ValueError("Enter one access token without spaces or line breaks.")
        try:
            _system_backend().set_password(self.service, source, value)
        except Exception:
            raise OSError(f"System credential storage is unavailable. You can use {variable} for this session.") from None

    def remove(self, source):
        variable = self._variable(source)
        try:
            backend = _system_backend()
            if backend.get_password(self.service, source):
                backend.delete_password(self.service, source)
        except Exception:
            raise OSError(f"System credential storage is unavailable. Check the credential service or {variable}.") from None
