"""Portable checks for the native Windows app's installer configuration and TLS validation."""
import http.client
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from integrations import windows_native as native


class NativeConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name)
        override = patch.object(native, "CONFIG", self.config)
        override.start()
        self.addCleanup(override.stop)

    def test_first_launch_probes_tailnet_ports_and_has_its_own_identity(self):
        probe = Mock(side_effect=[OSError("occupied"), 8791])
        result = native.settings("100.91.33.29", language="pt-BR", probe=probe)
        self.assertEqual(result["BIND_PORT"], "8791")
        self.assertEqual(result["PANEL_LANGUAGE"], "pt-BR")
        self.assertRegex(result["TMUX_SOCKET_NAME"], r"^deckaway-[0-9a-f]{16}$")
        self.assertEqual([call.args[1] for call in probe.call_args_list], [8790, 8791])

    def test_updating_keeps_existing_login_and_session_namespace(self):
        native.configure("100.90.20.3", 8799, "ru")
        original = native.read_settings()
        native.configure("100.90.20.4")
        updated = native.read_settings()
        self.assertEqual(updated, {**original, "BIND_HOST": "100.90.20.4"})

    def test_install_rejects_other_bind_addresses(self):
        for address in ("0.0.0.0", "127.0.0.1", "192.168.1.1", "100.63.255.1"):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, "Tailscale"):
                native.settings(address, 8790)
        self.assertFalse((self.config / "native.env").exists())

    @patch.object(native.ssl, "create_default_context", return_value=object())
    def test_runtime_fails_closed_when_ttyd_replies_without_client_certificate(self, _context):
        ttyd = Mock(poll=Mock(return_value=None))
        with patch.object(native, "terminal_http", side_effect=[200, 200]):
            with self.assertRaisesRegex(RuntimeError, "without the DeckAway client certificate"):
                native.wait_for_terminal(10240, object(), ttyd, self.config)
        with patch.object(native, "terminal_http", side_effect=[200, http.client.RemoteDisconnected()]):
            native.wait_for_terminal(10240, object(), ttyd, self.config)
