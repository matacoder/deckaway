import unittest
from urllib.parse import urlsplit

from integrations.local_recipes import get_recipe, recipes


class RecipeCatalogTests(unittest.TestCase):
    def test_recipes_pin_every_download_and_use_the_workstation_profile(self):
        catalog = recipes()
        self.assertEqual([recipe['id'] for recipe in catalog], ['qwen38-official-v1', 'qwen38-heretic-v1'])
        self.assertEqual(len({recipe['model']['alias'] for recipe in catalog}), 2)
        for recipe in catalog:
            with self.subTest(recipe=recipe['id']):
                self.assertEqual(recipe, get_recipe(recipe['id']))
                self.assertEqual(recipe['version'], 1)
                self.assertEqual(recipe['min_vram_mib'], 24000)
                self.assertIn('893209d5141406458fb8940fb2a5488c6235898f', recipe['source'])
                model = recipe['model']
                self.assertRegex(model['revision'], r'^[0-9a-f]{40}$')
                self.assertIn(f'/resolve/{model["revision"]}/{model["filename"]}', model['url'])
                runtime = recipe['runtime']
                self.assertEqual(runtime['executable'], 'llama-server')
                self.assertEqual(len(runtime['artifacts']), 2)
                for artifact in runtime['artifacts']:
                    self.assertIn(f'/download/{runtime["version"]}/{artifact["name"]}', artifact['url'])
                for download in [model, *runtime['artifacts']]:
                    self.assertEqual(urlsplit(download['url']).scheme, 'https')
                    self.assertRegex(download['sha256'], r'^[0-9a-f]{64}$')
                    self.assertGreater(download['size'], 0)
                args = recipe['args']
                for option, value in {
                    '-c': '131072', '--parallel': '1', '-ctk': 'q8_0', '-ctv': 'q8_0',
                    '--fit': 'off', '--spec-type': 'draft-mtp,ngram-mod', '--spec-draft-n-max': '6',
                }.items():
                    self.assertEqual(args[args.index(option) + 1], value)
                for option in ('-m', '--host', '--port', '--alias', '--api-key-file'):
                    self.assertNotIn(option, args)

    def test_callers_cannot_modify_a_versioned_record(self):
        original = get_recipe('qwen38-official-v1')
        changed = recipes()[0]
        changed['args'].clear()
        changed['model']['sha256'] = 'fake'
        changed['parameters']['context'] = 1
        changed['runtime']['artifacts'][0]['size'] = 1
        self.assertEqual(get_recipe('qwen38-official-v1'), original)
        with self.assertRaisesRegex(ValueError, 'Unknown local model recipe'):
            get_recipe('qwen38-official')

    def test_windows_keeps_the_recipe_model_and_pins_the_native_runtime(self):
        linux = recipes()
        windows = [value for value in recipes(platform='windows') if not value.get('engine')]
        self.assertEqual([value['id'] for value in windows], [value['id'] for value in linux])
        for native, existing in zip(windows, linux):
            self.assertEqual(native, get_recipe(native['id'], platform='windows'))
            self.assertEqual(native['platform'], 'windows')
            self.assertEqual(existing['platform'], 'linux')
            self.assertEqual(native['model'], existing['model'])
            self.assertEqual(native['args'], existing['args'])
            self.assertTrue(native['source'].endswith('.ps1'))
            runtime = native['runtime']
            self.assertEqual(runtime['executable'], 'llama-server.exe')
            self.assertEqual(runtime['version'], 'b12847')
            self.assertEqual([artifact['size'] for artifact in runtime['artifacts']], [232568835, 426314199])
            for artifact in runtime['artifacts']:
                self.assertTrue(artifact['url'].endswith('win-cuda-13.5-x64.zip'))
                self.assertRegex(artifact['sha256'], r'^[0-9a-f]{64}$')
        with self.assertRaisesRegex(ValueError, 'Unknown local model platform'):
            recipes(platform='other')

    def test_flash_next_heretic_is_windows_only_and_pins_strata_the_shards_and_the_patch(self):
        recipe_id = 'qwen38-flash-next-heretic-256k-v1'
        recipe = get_recipe(recipe_id, platform='windows')
        self.assertIn(recipe, recipes(platform='windows'))
        for other in ('linux', 'macos'):
            with self.assertRaisesRegex(ValueError, 'Unknown local model recipe'):
                get_recipe(recipe_id, platform=other)
        self.assertEqual(recipe['engine'], 'strata')
        self.assertIn('68dc8faf29396f6cd432ddd4427be41cc789d148', recipe['source'])
        self.assertEqual((recipe['min_vram_mib'], recipe['min_ram_mib']), (24000, 122880))
        self.assertEqual(recipe['runtime']['name'], 'Strata')
        self.assertEqual(recipe['runtime']['version'], '0.2.24')
        model, patch = recipe['model'], recipe['model']['patch']
        self.assertEqual(model['alias'], 'qwen3.8-flash-next-unsloth-custom-' + model['label'])
        self.assertEqual([item['name'][-20:] for item in model['files']],
                         [f'-0000{index}-of-00004.gguf' for index in range(1, 5)])
        self.assertEqual(model['size'], sum(item['size'] for item in model['files']))
        self.assertEqual(sum(patch['expected'].values()), 96)
        for download in [*model['files'], patch['file'], patch['key'], *recipe['runtime']['artifacts']]:
            self.assertEqual(urlsplit(download['url']).scheme, 'https')
            self.assertRegex(download['sha256'], r'^[0-9a-f]{64}$')
            self.assertTrue(download['url'].endswith('/' + download['name']))
        for download in model['files']:
            self.assertIn(f'/resolve/{model["revision"]}/', download['url'])
        self.assertEqual(recipe['args'][recipe['args'].index('--context') + 1], '256k')
        for option in ('--port', '--api-key', '--api-key-env', '--model-path', '--access', '--host'):
            self.assertNotIn(option, recipe['args'])

    def test_qwen4_on_basalt_is_windows_only_and_pins_every_download(self):
        recipe_id = 'qwen4-35b-a3b-basalt-256k-v1'
        recipe = get_recipe(recipe_id, platform='windows')
        self.assertIn(recipe, recipes(platform='windows'))
        for other in ('linux', 'macos'):
            with self.assertRaisesRegex(ValueError, 'Unknown local model recipe'):
                get_recipe(recipe_id, platform=other)
        self.assertEqual(recipe['engine'], 'basalt')
        self.assertIn('807a6b6d9c3b4e37c91e8da2e2fb50f3444ce6e5', recipe['source'])
        runtime, model = recipe['runtime'], recipe['model']
        self.assertEqual((runtime['name'], runtime['executable'], runtime['root']), ('Basalt', 'basalt.exe', 'basalt-0.6.2-sm86-win64'))
        self.assertEqual(model['files'], [{'name': model['filename'], 'url': model['url'], 'sha256': model['sha256'], 'size': model['size']}])
        self.assertIn(f'/resolve/{model["revision"]}/', model['url'])
        downloads = [*model['files'], *runtime['artifacts'], runtime['python'], *runtime['wheels'], *runtime['files']]
        for download in downloads:
            self.assertEqual(urlsplit(download['url']).scheme, 'https')
            self.assertRegex(download['sha256'], r'^[0-9a-f]{64}$')
            self.assertTrue(download['url'].endswith('/' + download['name']))
            self.assertGreater(download['size'], 0)
        self.assertTrue(all(wheel['name'].endswith(('-none-any.whl', '-win_amd64.whl')) for wheel in runtime['wheels']))
        self.assertTrue(all('cp313' in wheel['name'] or 'abi3' in wheel['name'] or '-none-' in wheel['name'] for wheel in runtime['wheels']))
        paths = [item['path'] for item in runtime['files']]
        self.assertIn('tools/model_file.py', paths)
        self.assertIn('tools/tokenizer.py', paths)
        self.assertTrue(any(path.startswith('data/profiles/qwen4') for path in paths))
        self.assertTrue(all('0652bb27d5e3e84cc67dcd0e0e76ed940385108a/' + item['path'] in item['url'] for item in runtime['files']))
        # The engine crashes with 4+ decodes; eight slots keep eight conversations cached.
        self.assertEqual((recipe['basalt']['limit'], recipe['basalt']['model']['max-running']), (3, 8))
        self.assertEqual(recipe['parameters']['context'], recipe['basalt']['model']['max-context'])
        self.assertNotIn('port', recipe['basalt']['engine'])

    def test_qwen4_on_seppia_is_windows_only_and_pins_every_download(self):
        heretic, stock = (get_recipe(name, platform='windows') for name in (
            'qwen4-35b-a3b-heretic-seppia-256k-v1', 'qwen4-35b-a3b-seppia-256k-v1'))
        for recipe in (heretic, stock):
            for other in ('linux', 'macos'):
                with self.assertRaisesRegex(ValueError, 'Unknown local model recipe'):
                    get_recipe(recipe['id'], platform=other)
            self.assertEqual(recipe['engine'], 'seppia')
            self.assertIn('dc166cce1e83f352977d613f6f353199521c8b5c', recipe['source'])
            model = recipe['model']
            self.assertEqual(model['size'], sum(file['size'] for file in model['files']))
            for download in [*model['files'], *recipe['runtime']['artifacts'], *recipe['draft']]:
                self.assertEqual(urlsplit(download['url']).scheme, 'https')
                self.assertRegex(download['sha256'], r'^[0-9a-f]{64}$')
                self.assertTrue(download['url'].endswith('/' + download['name']))
            self.assertTrue(all(f'/resolve/{model["revision"]}/' in file['url'] for file in model['files']))
            self.assertEqual(recipe['args'][recipe['args'].index('--ctx') + 1], str(recipe['parameters']['context']))
            # The default queue of four turns away the sixth agent.
            self.assertGreaterEqual(int(recipe['args'][recipe['args'].index('--max-queue') + 1]), 16)
            for option in ('--port', '--host', '--api-key', '--api-key-file', '--model-id', '--drafter-path'):
                self.assertNotIn(option, recipe['args'])
        self.assertEqual(len(heretic['model']['files']), 1)  # one file may be served from another drive
        self.assertEqual([file['name'][-19:] for file in stock['model']['files']], ['-00001-of-00002.gguf'[-19:], '-00002-of-00002.gguf'[-19:]])

    def test_the_windows_menu_offers_seppia_first_then_the_basalt_models(self):
        ids = [recipe['id'] for recipe in recipes(platform='windows')]
        self.assertEqual(ids[:2], ['qwen4-35b-a3b-heretic-seppia-256k-v1', 'qwen4-35b-a3b-seppia-256k-v1'])
        self.assertEqual(ids[2:5], ['qwen4-35b-a3b-heretic-basalt-256k-v1', 'qwen4-35b-a3b-basalt-256k-v1',
                                   'qwen38-flash-next-basalt-256k-v1'])
        flash = get_recipe('qwen38-flash-next-basalt-256k-v1', platform='windows')
        # Flash-Next's engine falls over on parallel requests: one at a time, experts kept in RAM.
        self.assertEqual((flash['basalt']['limit'], flash['basalt']['model']['max-running']), (1, 4))
        self.assertTrue(flash['basalt']['engine']['resident-experts'])
        self.assertIn('/resolve/04e6599c57eb043058f1514ce4491f0b730601f3/Qwen3.8-FN-UD-IQ4_XS.basalt', flash['model']['url'])

    def test_the_heretic_qwen4_pack_is_built_from_pinned_inputs_and_checked_against_a_pinned_result(self):
        from integrations import local_basalt_recipes, local_recipes
        self.assertEqual(local_basalt_recipes.MIN_VRAM_MIB, local_recipes.MIN_VRAM_MIB)
        recipe = get_recipe('qwen4-35b-a3b-heretic-basalt-256k-v1', platform='windows')
        model, build, runtime = recipe['model'], recipe['model']['build'], recipe['runtime']
        self.assertEqual(model['files'], [{'name': 'Qwen4-35B-A3B-Heretic-Q4_K_M-MTP.basalt', 'url': '',
                                           'sha256': model['sha256'], 'size': 37515665304}])
        self.assertRegex(model['sha256'], r'^[0-9a-f]{64}$')
        self.assertIn('/resolve/92d5a6c6dd014ae2b13dfb5a29a1e192dcf483f5/Qwen4-35B-A3B-Heretic-Q4_K_M.gguf', build['source']['url'])
        self.assertEqual(build['base'], get_recipe('qwen4-35b-a3b-basalt-256k-v1', platform='windows')['model']['files'][0])
        self.assertIn('--compat-bf16', build['args'])
        for option in ('--gguf', '--sections-from', '--out', '--name', '--force'):
            self.assertNotIn(option, build['args'])
        paths = [item['path'] for item in runtime['files']]
        self.assertIn('tools/convert/convert.py', paths)
        self.assertIn('tools/convert/arch/qwen4exp.py', paths)
        self.assertFalse(any('/test_' in path or '/testdata/' in path for path in paths))
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(runtime['profiles'], [{'from': 'qwen4exp-41x256.prof', 'to': 'qwen4exp-40x256.prof'}])
        self.assertIn('data/profiles/qwen4exp-41x256.prof', paths)
        self.assertEqual((recipe['basalt']['limit'], recipe['basalt']['model']['max-running']), (3, 8))

    def test_macos_pins_the_32k_metal_profile(self):
        recipe_id = 'qwen35-9b-q4-k-m-32k-macos-v1'
        recipe = get_recipe(recipe_id, platform='macos')
        self.assertEqual(recipes(platform='macos'), [recipe])
        self.assertEqual(recipe['name'], 'Qwen3.5 9B Q4_K_M · 32K')
        self.assertEqual(recipe['memory_kind'], 'unified')
        self.assertEqual(recipe['min_memory_mib'], 16384)
        self.assertEqual(recipe['model'], {
            'repo': 'unsloth/Qwen3.5-9B-GGUF',
            'revision': '3885219b6810b007914f3a7950a8d1b469d598a5',
            'filename': 'Qwen3.5-9B-Q4_K_M.gguf',
            'url': ('https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/'
                    '3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf'),
            'alias': 'qwen35-9b',
            'sha256': '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8',
            'size': 5680522464,
        })
        self.assertEqual(recipe['runtime'], {
            'version': 'b12852',
            'executable': 'llama-server',
            'min_macos_version': '13.3',
            'artifacts': [{
                'name': 'llama-b12852-bin-macos-arm64.tar.gz',
                'url': 'https://github.com/ggml-org/llama.cpp/releases/download/b12852/llama-b12852-bin-macos-arm64.tar.gz',
                'sha256': '741bf2d77ccf96eebb909c70874874b6e81fae9b2376f8cc91d00f2833e3743d',
                'size': 16966736,
            }],
        })
        self.assertEqual(recipe['parameters'], {
            'context': 32768, 'parallel': 1, 'kv_cache': 'q8_0', 'reasoning_budget': 256, 'reasoning_effort': 'none',
        })
        self.assertEqual(recipe['args'], [
            '-c', '32768', '-np', '1', '-ngl', 'auto', '--fit', 'on', '--jinja', '-fa', 'on',
            '-ctk', 'q8_0', '-ctv', 'q8_0', '--cache-ram', '0', '--reasoning', 'off', '--reasoning-budget', '256',
            '--reasoning-effort', 'none',
        ])
        for other_platform in ('linux', 'windows'):
            with self.assertRaisesRegex(ValueError, 'Unknown local model recipe'):
                get_recipe(recipe_id, platform=other_platform)
        with self.assertRaisesRegex(ValueError, 'Unknown local model recipe'):
            get_recipe('qwen38-official-v1', platform='macos')
