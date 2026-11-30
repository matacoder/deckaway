"""Load the real application with only temporary files and test credentials."""
import importlib.util
import os
import sys
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
PNG = bytes.fromhex("89504e470d0a1a0a") + b"test-image"


def require_crypto(test):
    """Use the pinned cryptography if this machine has it; CI installs it and must not skip."""
    sys.path.insert(0, str(ROOT))
    from integrations import dependencies
    try:
        import cryptography  # noqa: F401
        return
    except ImportError:
        pass
    if dependencies.activate():
        return
    if os.environ.get("AGENT_DECK_REQUIRE_CRYPTO"):
        test.fail("cryptography is required: run python3 -m integrations.dependencies")
    test.skipTest("cryptography not installed: run python3 -m integrations.dependencies")


class PanelCase(unittest.TestCase):
    # unittest.TestCase.enterContext was added in 3.11; production Ubuntu 22.04 uses 3.10.
    def enterContext(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory(prefix="agent-deck-test-", dir="/tmp"))
        self.home = Path(temporary).resolve()
        (self.home / ".config/cc-panel").mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {
            "PANEL_LANGUAGE": "ru", "PANEL_PASSWORD": "test-password-only", "PANEL_USER": "test-user",
            "BIND_HOST": "127.0.0.1", "PROJECTS_DIR": str(self.home / "projects"),
            "TTYD_SOCK": str(self.home / "ttyd.sock"),
            "UPDATE_REPO": "", "CHECKOUT": "",
        }))
        # A CI runner sits in a private network: no test may search or open the real one.
        self.enterContext(patch("integrations.lan.lan_address", return_value=None))
        # Python 3.10 pathlib keeps a reference to expanduser that bypasses our os.path patch.
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        # Redirect expanduser, rather than change HOME or touch installed secrets.
        original = os.path.expanduser
        self.enterContext(patch("os.path.expanduser", side_effect=lambda path:
            str(self.home) + path[1:] if path == "~" or path.startswith("~/") else original(path)))
        spec = importlib.util.spec_from_file_location("isolated_panel", ROOT / "panel/panel.py")
        self.enterContext(patch.object(sys, "path", [str(ROOT / "panel"), *sys.path]))
        self.panel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.panel)
        self.panel.tmux = Mock(side_effect=AssertionError("unexpected real tmux command"))
        self.enterContext(patch.object(self.panel.subprocess, "run",
            side_effect=AssertionError("unexpected external command")))
        self.enterContext(patch.object(self.panel.subprocess, "Popen",
            side_effect=AssertionError("unexpected external process")))
        self.panel.http_json = Mock(side_effect=AssertionError("unexpected external HTTP request"))

    def allow_session(self, agent="codex"):
        self.panel.session_exists = Mock(return_value=True)
        self.panel.opt = Mock(return_value=agent)
        self.panel.tmux = Mock(return_value="")
        self.pasted = []
        def prepare(args, **kwargs):
            if args[:2] != ["tmux", "load-buffer"]:
                raise AssertionError("unexpected external command")
            self.pasted.append(kwargs["input"])
            return SimpleNamespace(returncode=0, stderr="", stdout="")
        self.panel.subprocess.run.side_effect = prepare
        self.enterContext(patch.object(self.panel.time, "sleep"))

    def upload(self, name="demo", image=PNG):
        import base64
        return self.panel.action_upload({"name": name, "data": base64.b64encode(image).decode()})["attachment"]
