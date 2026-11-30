import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from integrations import model_inventory


_UUID_0 = 'GPU-00000000-0000-0000-0000-000000000000'
_UUID_1 = 'GPU-11111111-1111-1111-1111-111111111111'
_UUID_2 = 'GPU-22222222-2222-2222-2222-222222222222'
_UUID_3 = 'GPU-33333333-3333-3333-3333-333333333333'


class GpuDiscoveryTests(unittest.TestCase):
    def test_gpu_memory_is_per_card_and_invalid_rows_are_skipped(self):
        output = f"""
2, {_UUID_2}, NVIDIA GeForce RTX 4090 Laptop GPU, 16000, 15500
1, {_UUID_1}, NVIDIA GeForce RTX 3090, 24564, 12000
0, {_UUID_0}, NVIDIA GeForce RTX 4080, 16000, 15490
3, {_UUID_3}, NVIDIA GeForce RTX 5090, 32607, 40000
4, bogus, NVIDIA GeForce RTX 3090, 25000, 25000
5, {_UUID_3}, NVIDIA GeForce RTX 5090, 32607, [N/A]
7, {_UUID_1}, NVIDIA GeForce RTX 3090, 24564, 24564
"malformed quoted row, unused, 10000
"""
        cards = model_inventory.parse_gpus(output)
        self.assertEqual([card['index'] for card in cards], [0, 1, 2])
        self.assertEqual([card['id'] for card in cards if card['eligible']], [_UUID_1])
        self.assertEqual(cards[1]['total_mib'], 24564)
        self.assertEqual(cards[1]['free_mib'], 12000)

    @patch.object(model_inventory.platform, 'system', return_value='Linux')
    @patch.object(model_inventory.platform, 'machine', return_value='x86_64')
    @patch.object(model_inventory.shutil, 'which', return_value='/usr/bin/nvidia-smi')
    @patch.object(model_inventory.subprocess, 'run')
    def test_hardware_reasons_and_bounded_query(self, run, _which, _machine, _system):
        run.return_value = subprocess.CompletedProcess([], 0, f'0, {_UUID_0}, GeForce RTX 5090, 32607, 32000')
        cards, reason = model_inventory._hardware()
        self.assertEqual(reason, '')
        self.assertTrue(cards[0]['eligible'])
        self.assertIn('--query-gpu=index,uuid,name,memory.total,memory.free', run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs['input'], '')
        self.assertLessEqual(run.call_args.kwargs['timeout'], 2)

        run.return_value = subprocess.CompletedProcess(
            [], 0, f'0, {_UUID_0}, GeForce RTX 4090, 23999, 23999\n1, {_UUID_1}, GeForce RTX 3090, 20000, 20000',
        )
        self.assertEqual(model_inventory._hardware()[1], 'unsupported_gpu')
        run.side_effect = subprocess.TimeoutExpired('nvidia-smi', 2)
        self.assertEqual(model_inventory._hardware(), ([], 'nvidia_unavailable'))

    @patch.object(model_inventory.platform, 'system', return_value='Darwin')
    @patch.object(model_inventory.shutil, 'which')
    def test_other_platforms_are_explicitly_unsupported(self, which, _system):
        self.assertEqual(model_inventory._hardware(), ([], 'unsupported_platform'))
        which.assert_not_called()


class MacHardwareDiscoveryTests(unittest.TestCase):
    def setUp(self):
        for attribute, value in {
            'system': 'Darwin', 'machine': 'arm64', 'mac_ver': ('15.7.4', ('', '', ''), 'arm64'),
        }.items():
            mocked = patch.object(model_inventory.platform, attribute, return_value=value)
            setattr(self, attribute, mocked.start())
            self.addCleanup(mocked.stop)
        self.outputs = {
            'SPDisplaysDataType': json.dumps({
                'SPDisplaysDataType': [{
                    'sppci_model': 'Apple M1', 'sppci_device_type': 'spdisplays_gpu',
                    'spdisplays_mtlgpufamilysupport': 'spdisplays_metal3',
                }],
            }),
            'hw.memsize': str(16 * 1024**3),
        }
        run = patch.object(model_inventory.subprocess, 'run', side_effect=self.run_command)
        self.run = run.start()
        self.addCleanup(run.stop)

    def run_command(self, args, **kwargs):
        self.assertEqual(kwargs['input'], '')
        self.assertLessEqual(kwargs['timeout'], 5)
        key = args[-1] if args[0] == '/usr/sbin/sysctl' else args[1]
        return subprocess.CompletedProcess(args, 0, self.outputs.get(key, ''))

    def test_native_metal_inventory_reports_total_unified_memory_and_reuses_explicit_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            root = home / 'bench' / 'weights'
            root.mkdir(parents=True)
            (root / 'test.gguf').write_bytes(b'GGUF-model')
            report = model_inventory.inventory(roots=[root], home=home, platform='macos')
        self.assertTrue(report['supported'])
        self.assertEqual(report['platform'], 'macos')
        self.assertEqual(report['memory_kind'], 'unified')
        self.assertEqual(report['gpus'], [{
            'id': 'metal-default', 'index': 0, 'name': 'Apple M1', 'total_mib': 16384,
            'free_mib': None, 'memory_kind': 'unified', 'eligible': True,
        }])
        self.assertEqual([item['path'] for item in report['candidates']], [str(root / 'test.gguf')])

    def test_old_macos_missing_metal_and_low_memory_report_distinct_reasons(self):
        self.mac_ver.return_value = ('13.2.1', ('', '', ''), 'arm64')
        self.assertEqual(model_inventory.macos_hardware(), ([], 'macos_version'))
        self.run.assert_not_called()

        self.mac_ver.return_value = ('13.3', ('', '', ''), 'arm64')
        displays = self.outputs.pop('SPDisplaysDataType')
        self.assertEqual(model_inventory.macos_hardware(), ([], 'metal_unavailable'))
        self.outputs['SPDisplaysDataType'] = displays
        self.outputs['hw.memsize'] = 'invalid'
        self.assertEqual(model_inventory.macos_hardware(), ([], 'macos_memory_unavailable'))
        self.outputs['hw.memsize'] = str(8 * 1024**3)
        devices, reason = model_inventory.macos_hardware()
        self.assertEqual(reason, 'insufficient_unified_memory')
        self.assertFalse(devices[0]['eligible'])
        self.assertEqual(devices[0]['total_mib'], 8192)

    def test_intel_and_rosetta_are_reported_separately(self):
        self.machine.return_value = 'x86_64'
        self.assertEqual(model_inventory.macos_hardware(), ([], 'macos_intel'))
        self.outputs['sysctl.proc_translated'] = '1'
        self.assertEqual(model_inventory.macos_hardware(), ([], 'macos_rosetta'))
        self.outputs['sysctl.proc_translated'] = ''
        self.outputs['hw.optional.arm64'] = '1'
        self.assertEqual(model_inventory.macos_hardware(), ([], 'macos_rosetta'))


class ModelDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / 'home'
        self.home.mkdir()
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        hardware = patch.object(model_inventory, '_hardware', return_value=([], 'nvidia_unavailable'))
        hardware.start()
        self.addCleanup(hardware.stop)

    def file(self, name, content=b'GGUF-model'):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def test_default_inventory_keeps_linux_contract_on_a_darwin_host(self):
        with patch.object(sys, 'platform', 'darwin'), patch.object(model_inventory, 'macos_hardware') as mac:
            report = model_inventory.inventory(home=self.home)
        self.assertEqual(report['platform'], 'linux')
        mac.assert_not_called()

    def test_known_roots_and_custom_directories_yield_reusable_files(self):
        local = self.file('.lmstudio/models/vendor/model/Local.gguf')
        hf_repo = '.cache/huggingface/hub/models--vendor--model'
        blob = self.file(f'{hf_repo}/blobs/{"e" * 64}')
        snapshot = self.home / hf_repo / 'snapshots/abc/HF.gguf'
        snapshot.parent.mkdir(parents=True)
        snapshot.symlink_to(blob)
        direct_hf = self.file(f'{hf_repo}/snapshots/abc/Direct.gguf')
        ollama_blob = self.file(f'.ollama/models/blobs/sha256-{"a" * 64}')
        self.file('.ollama/models/manifests/registry.ollama.ai/library/model/latest', json.dumps({
            'layers': [
                {'mediaType': 'application/vnd.ollama.image.model', 'digest': f'sha256:{"a" * 64}'},
                {'mediaType': 'application/vnd.ollama.image.model', 'digest': 'sha256:../../outside.gguf'},
            ],
        }).encode())
        self.file('.ollama/models/manifests/registry.ollama.ai/library/model/bad', b'bad json')
        default = self.file('models/Default.GGUF')
        custom = self.file('weights-installed/custom.gguf')
        self.file('weights-installed/NotAGGUF.gguf', b'not a model')
        hardlink = self.home / 'models/duplicate.gguf'
        hardlink.hardlink_to(local)
        roots = [self.home / 'weights-installed', self.home / 'models']

        result = model_inventory.inventory(roots=roots, home=self.home)
        self.assertFalse(result['supported'])
        self.assertEqual(result['platform'], 'linux')
        self.assertFalse(result['truncated'])
        self.assertGreater(result['free_disk_bytes'], 0)
        found = {item['name']: (item['path'], item['source']) for item in result['candidates']}
        self.assertEqual(found, {
            'Local.gguf': (str(local), 'lmstudio'),
            'HF.gguf': (str(blob), 'huggingface'),
            'Direct.gguf': (str(direct_hf), 'huggingface'),
            'model:latest': (str(ollama_blob), 'ollama'),
            'Default.GGUF': (str(default), 'models'),
            'custom.gguf': (str(custom), 'custom'),
        })
        self.assertEqual(result['candidates'], model_inventory.inventory(roots=roots, home=self.home)['candidates'])
        candidate = next(item for item in result['candidates'] if item['name'] == 'custom.gguf')
        custom.write_bytes(b'GGUF-different-data')
        updated = next(
            item for item in model_inventory.inventory(roots=roots, home=self.home)['candidates']
            if item['name'] == 'custom.gguf'
        )
        self.assertNotEqual(candidate['id'], updated['id'])
        self.assertEqual(updated['size'], custom.stat().st_size)

    def test_symlinks_cannot_escape_roots_or_reach_private_data(self):
        outside = self.file('other/hidden.gguf')
        private = self.file('.config/cc-panel/model-secret.gguf')
        local = self.file('models/public.gguf')
        (local.parent / 'outside.gguf').symlink_to(outside)
        (local.parent / 'loop').symlink_to(local.parent, target_is_directory=True)
        (self.home / 'private-link').symlink_to(private.parent, target_is_directory=True)
        hf = self.home / '.cache/huggingface/hub'
        snapshot = hf / 'models--vendor--model/snapshots/abc'
        snapshot.mkdir(parents=True)
        (snapshot / 'escape.gguf').symlink_to(outside)
        (snapshot / 'loop.gguf').symlink_to(snapshot / 'loop.gguf')
        (hf / 'bad.gguf').symlink_to(snapshot)
        (hf / 'root.gguf').symlink_to(local)
        reports = model_inventory.inventory(
            roots=['/', self.home, private.parent, self.home / 'private-link'], home=self.home,
        )
        self.assertEqual([item['path'] for item in reports['candidates']], [str(local)])
        self.assertNotIn(str(private.parent), reports['roots'])

    def test_incomplete_search_announces_bounded_roots_depth_entries_and_results(self):
        model = self.file('models/nested/deep.gguf')
        roots = [self.home / f'custom-{index}' for index in range(4)]
        for root in roots:
            root.mkdir()
        with patch.object(model_inventory, 'MAX_CUSTOM_ROOTS', 2), patch.object(model_inventory, 'MAX_DEPTH', 0):
            report = model_inventory.inventory(roots=iter(roots), home=self.home)
            self.assertTrue(report['truncated'])
            self.assertEqual(report['roots'][-2:], list(map(str, roots[:2])))
            self.assertEqual(report['candidates'], [])
        with patch.object(model_inventory, 'MAX_ENTRIES', 1):
            self.file('models/unused.txt')
            report = model_inventory.inventory(home=self.home)
            self.assertTrue(report['truncated'])
        with patch.object(model_inventory, 'MAX_CANDIDATES', 1):
            self.file('models/second.gguf')
            report = model_inventory.inventory(home=self.home)
            self.assertTrue(report['truncated'])
            self.assertEqual(len(report['candidates']), 1)
        self.assertEqual(model.read_bytes(), b'GGUF-model')

    def test_ollama_only_uses_model_layers_with_gguf_magic(self):
        self.file(f'.ollama/models/blobs/sha256-{"a" * 64}', b'CHNG')
        self.file(f'.ollama/models/blobs/sha256-{"b" * 64}')
        self.file('.ollama/models/manifests/registry.ollama.ai/library/model/latest', json.dumps({
            'layers': [
                {'mediaType': 'application/vnd.ollama.image.model', 'digest': f'sha256:{"a" * 64}'},
                {'mediaType': 'application/vnd.ollama.image.template', 'digest': f'sha256:{"b" * 64}'},
            ],
        }).encode())
        self.assertEqual(model_inventory.inventory(home=self.home)['candidates'], [])
