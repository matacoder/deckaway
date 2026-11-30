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
        windows = recipes(platform='windows')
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
