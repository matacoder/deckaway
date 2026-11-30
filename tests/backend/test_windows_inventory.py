import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

from integrations import windows_inventory

_UUID = 'GPU-00000000-0000-0000-0000-000000000000'
_GPU = f'0, {_UUID}, NVIDIA GeForce RTX 3090, 24564, 23000'


class WindowsInventoryTests(unittest.TestCase):
    def test_native_inventory_passes_only_the_bounded_windows_roots(self):
        candidate = {'id': 'a' * 64, 'path': r'D:\Weights [local]\Qwen.gguf', 'name': 'Qwen.gguf', 'size': 16384, 'source': 'custom'}
        invoke = Mock(return_value={
            'reason': '', 'nvidia_smi': _GPU, 'roots': [r'D:\Weights [local]'],
            'candidates': [candidate, dict(candidate, path='/mnt/d/other.gguf')], 'free_disk_bytes': 19000,
        })
        roots = [rf'D:\Weights {n}' for n in range(9)]
        transport = object()
        result = windows_inventory.inventory(roots, invoke=invoke, windows=transport)
        self.assertTrue(result['supported'])
        self.assertEqual(result['platform'], 'windows')
        self.assertEqual(result['candidates'], [candidate])
        self.assertEqual(result['gpus'][0]['id'], _UUID)
        self.assertEqual(result['gpus'][0]['free_mib'], 23000)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['free_disk_bytes'], 19000)
        invoke.assert_called_once_with(windows_inventory.WINDOWS_INVENTORY_SCRIPT, {'roots': roots[:8]}, timeout=20, windows=transport)
        self.assertTrue(windows_inventory.WINDOWS_INVENTORY_SCRIPT.isascii())

    def test_paths_are_drive_absolute_without_stream_names(self):
        invoke = Mock()
        for root in (r'\\server\share', r'\\?\D:\models', 'D:relative', r'D:\models:stream', '/mnt/d/models', 7):
            with self.subTest(root=root), self.assertRaisesRegex(ValueError, 'absolute Windows model folders'):
                windows_inventory.inventory([root], invoke=invoke)
        invoke.assert_not_called()

    def test_missing_windows_transport_and_ineligible_hardware_are_distinct(self):
        unavailable = windows_inventory.inventory(invoke=Mock(side_effect=OSError('private path')))
        self.assertEqual(unavailable['reason'], 'windows_unavailable')
        self.assertNotIn('private path', str(unavailable))
        for received, reason in [
            ({'reason': 'unsupported_platform'}, 'unsupported_platform'),
            ({'reason': 'powershell_unsupported'}, 'powershell_unsupported'),
            ({'reason': '', 'nvidia_smi': 'malformed'}, 'nvidia_unavailable'),
            ({'reason': '', 'nvidia_smi': _GPU.replace('24564, 23000', '16200, 16000')}, 'unsupported_gpu'),
            ({'reason': '', 'roots': None}, 'windows_unavailable'),
        ]:
            with self.subTest(reason=reason):
                report = windows_inventory.inventory(invoke=Mock(return_value=received))
                self.assertFalse(report['supported'])
                self.assertEqual(report['reason'], reason)

    def test_existing_server_detection_reports_aliases_only_from_local_ports(self):
        invoke = Mock(return_value={'reason': '', 'nvidia_smi': _GPU, 'existing_servers': [
            {'url': 'http://127.0.0.1:8090', 'models': ['qwen/qwen3.8-27b', {}, '\r\ninvalid'], 'authentication_required': False},
            {'url': 'http://127.0.0.1:1234', 'models': [], 'authentication_required': True},
            {'url': 'https://example.invalid:8090', 'models': ['wrong'], 'authentication_required': False},
        ]})
        result = windows_inventory.inventory(invoke=invoke)
        self.assertEqual(result['existing_servers'], [
            {'url': 'http://127.0.0.1:8090', 'models': ['qwen/qwen3.8-27b'], 'authentication_required': False},
            {'url': 'http://127.0.0.1:1234', 'models': [], 'authentication_required': True},
        ])


@unittest.skipUnless(os.name == 'nt' and shutil.which('powershell.exe'), 'requires native Windows PowerShell')
class NativeWindowsInventoryTests(unittest.TestCase):
    def test_powershell_reads_windows_model_folders_and_respects_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            home = base / 'Profile'
            local = home / 'AppData/Local'
            custom = base / 'Weights [fixture]'
            models = home / '.lmstudio/models'
            outside = base / 'outside'
            hf = home / '.cache/huggingface/hub/models--org--model'
            blobs = hf / 'blobs'
            snapshot = hf / 'snapshots/abc'
            ollama = home / '.ollama/models'
            manifest = ollama / 'manifests/registry.ollama.ai/library/test/latest'
            for directory in (local, custom, models, outside, blobs, snapshot, manifest.parent, ollama / 'blobs'):
                directory.mkdir(parents=True)
            (models / 'local.gguf').write_bytes(b'GGUF-lmstudio')
            (custom / 'custom.GGUF').write_bytes(b'GGUF-custom')
            (custom / 'not-a-model.gguf').write_bytes(b'bad data')
            (outside / 'hidden.gguf').write_bytes(b'GGUF-outside')
            (snapshot / 'copied.gguf').write_bytes(b'GGUF-HF')
            (blobs / ('a' * 64)).write_bytes(b'GGUF-HF-blob')
            expected = {'local.gguf', 'custom.GGUF', 'copied.gguf', 'test:latest'}
            try:
                (snapshot / 'linked.gguf').symlink_to(Path('../..') / 'blobs' / ('a' * 64))
            except OSError:
                pass
            else:
                expected.add('linked.gguf')
            for alias, target in [(snapshot / 'escape.gguf', outside / 'hidden.gguf'),
                                  (custom / 'escape.gguf', outside / 'hidden.gguf')]:
                try:
                    alias.symlink_to(target)
                except OSError:
                    break  # Developer Mode or the symbolic link privilege may be disabled.
            digest = 'b' * 64
            (ollama / 'blobs' / f'sha256-{digest}').write_bytes(b'GGUF-ollama')
            manifest.write_text(json.dumps({'layers': [
                {'mediaType': 'application/vnd.ollama.image.model', 'digest': 'sha256:' + digest},
            ]}), encoding='ascii')

            script = base / 'inventory.ps1'
            script.write_text(windows_inventory.WINDOWS_INVENTORY_SCRIPT, encoding='ascii')
            payload = base64.b64encode(json.dumps({'roots': [str(custom)]}).encode('utf-8')).decode('ascii')
            wrapper = (
                "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n"
                "$DeckAwayPayload = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString("
                f"[Convert]::FromBase64String('{payload}')))\n"
                "& $env:DECKAWAY_INVENTORY_TEST_SCRIPT | ConvertTo-Json -Depth 10 -Compress"
            )
            command = base64.b64encode(wrapper.encode('utf-16-le')).decode('ascii')
            env = {
                key: value for key, value in os.environ.items() if key not in
                ('HF_HOME', 'HF_HUB_CACHE', 'HUGGINGFACE_HUB_CACHE', 'XDG_CACHE_HOME', 'OLLAMA_MODELS')
            }
            env.update(USERPROFILE=str(home), LOCALAPPDATA=str(local), DECKAWAY_INVENTORY_TEST_SCRIPT=str(script))
            done = subprocess.run(
                ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', command],
                env=env, capture_output=True, input='', text=True, encoding='utf-8', timeout=25, check=True,
            )
            result = json.loads(done.stdout)
            self.assertEqual({item['name'] for item in result['candidates']}, expected)
            if 'linked.gguf' in expected:
                linked = next(item for item in result['candidates'] if item['name'] == 'linked.gguf')
                self.assertEqual(linked['path'], str(blobs / ('a' * 64)))
            self.assertIn(str(custom), result['roots'])
            self.assertFalse(result['truncated'])
