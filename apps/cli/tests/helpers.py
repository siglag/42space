"""Test sandbox: a fake HOME + goinfre and a local HTTP server.
Nothing here touches the real home directory."""

from __future__ import annotations

import contextlib
import functools
import http.server
import io
import os
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

from space42.core import manifest
from space42.core.paths import Paths
from space42.lib.fs import sha256_file


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


class Sandbox(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="42space-test-")
        base = Path(self._tmp.name)
        self.home = base / "home"
        self.goinfre = base / "goinfre" / "student"
        self.www = base / "www"
        for directory in (self.home, self.goinfre, self.www):
            directory.mkdir(parents=True)
        self._env = {
            "SPACE42_HOME": str(self.home),
            "SPACE42_GOINFRE": str(self.goinfre),
            "SPACE42_USER": "student",
            "SPACE42_MACHINE_ID": "machine-a",
            "SPACE42_ALLOW_HTTP": "1",
            "SPACE42_OFFLINE": "",
            "NO_COLOR": "1",
            # ignore the developer's git config so tests behave as on a fresh account (and in CI)
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self._saved = {key: os.environ.get(key) for key in self._env}
        os.environ.update(self._env)
        self.paths = Paths.detect()
        handler = functools.partial(QuietHandler, directory=str(self.www))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    # ---- fixtures ----------------------------------------------------------
    def make_tool_archive(self, name: str, version: str, top: str | None = None) -> tuple[str, str]:
        """Create name-version.tar.gz containing <top>/bin/<name> printing the version."""
        top = top or f"{name}-{version}"
        archive = self.www / f"{name}-{version}.tar.gz"
        script = f"#!/bin/sh\necho {name} v{version}\n".encode()
        with tarfile.open(archive, "w:gz") as tar:
            for directory in (top, f"{top}/bin"):
                info = tarfile.TarInfo(directory)
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tar.addfile(info)
            info = tarfile.TarInfo(f"{top}/bin/{name}")
            info.size = len(script)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(script))
        return f"{self.base_url}/{name}-{{version}}.tar.gz", sha256_file(archive)

    def add_archive_spec(self, name: str, version: str, **extra) -> dict:
        url, digest = self.make_tool_archive(name, version)
        data = {
            "name": name,
            "version": version,
            "strategy": "archive",
            "source": {"url": url, "strip": 1, "sha256": digest},
            "expose": {"bin": [f"bin/{name}"]},
            "verify": {"run": ["{prefix}/bin/" + name], "expect": "v{version}"},
        }
        data.update(extra)
        self.paths.tools_d.mkdir(parents=True, exist_ok=True)
        manifest.save_spec(self.paths, data)
        return data

    @contextlib.contextmanager
    def env(self, **values: str):
        saved = {key: os.environ.get(key) for key in values}
        os.environ.update(values)
        try:
            yield
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
