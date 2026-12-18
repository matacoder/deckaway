"""Versioned local inference recipes shipped with DeckAway."""
from copy import deepcopy

from . import local_basalt_recipes as basalt
from . import local_seppia as seppia

MIN_VRAM_MIB = 24000
MIN_UNIFIED_MEMORY_MIB = 16 * 1024
MIN_MACOS_VERSION = (13, 3)

_SOURCE = 'https://github.com/matacoder/3090-ai-recepts/blob/893209d5141406458fb8940fb2a5488c6235898f/'
_RUNTIME_VERSION = 'b12847'
_MACOS_RUNTIME_VERSION = 'b12852'
_NVIDIA_PLATFORMS = ('linux', 'windows')
_MACOS_MODEL_REPO = 'unsloth/Qwen3.5-9B-GGUF'
_MACOS_MODEL_REVISION = '3885219b6810b007914f3a7950a8d1b469d598a5'


def _runtime(version, executable, files):
    download = f'https://github.com/ggml-org/llama.cpp/releases/download/{version}'
    return {
        'version': version,
        'executable': executable,
        'artifacts': [
            {'name': name, 'url': f'{download}/{name}', 'sha256': sha256, 'size': size}
            for name, sha256, size in files
        ],
    }


_RUNTIMES = {
    'linux': _runtime(_RUNTIME_VERSION, 'llama-server', (
        (
            f'llama-{_RUNTIME_VERSION}-bin-ubuntu-cuda-12.8-x64.tar.gz',
            'c6c776bc19f6e1e4d1265837e12d47e4392bcf7e8f5b2d764fe6b2285677e90d',
            227462811,
        ),
        (
            f'cudart-llama-{_RUNTIME_VERSION}-bin-ubuntu-cuda-12.8-x64.tar.gz',
            'faf5e3738c681e401d7cdf801bd1711e4127d1f05508a2f1d883ce135063d50c',
            594379368,
        ),
    )),
    'windows': _runtime(_RUNTIME_VERSION, 'llama-server.exe', (
        (
            f'llama-{_RUNTIME_VERSION}-bin-win-cuda-13.5-x64.zip',
            '4fff5244cf816eee201a6ad62ddf43db38f72368dfeea85b4d36e086fc8fb6e2',
            232568835,
        ),
        (
            'cudart-llama-bin-win-cuda-13.5-x64.zip',
            'c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba',
            426314199,
        ),
    )),
    'macos': {
        **_runtime(_MACOS_RUNTIME_VERSION, 'llama-server', (
            (
                f'llama-{_MACOS_RUNTIME_VERSION}-bin-macos-arm64.tar.gz',
                '741bf2d77ccf96eebb909c70874874b6e81fae9b2376f8cc91d00f2833e3743d',
                16966736,
            ),
        )),
        'min_macos_version': '.'.join(map(str, MIN_MACOS_VERSION)),
    },
}
_PARAMETERS = {
    'context': 131072,
    'parallel': 1,
    'kv_cache': 'q8_0',
    'mtp': 6,
    'ngram': True,
}


def _model(repo, revision, filename, sha256, size, alias):
    return {
        'repo': repo,
        'revision': revision,
        'filename': filename,
        'sha256': sha256,
        'size': size,
        'url': f'https://huggingface.co/{repo}/resolve/{revision}/{filename}',
        'alias': alias,
    }


def _qwen_recipe(recipe_id, name, sources, repo, revision, filename, sha256, size, alias):
    # Model location, API bind, port, alias and authentication are chosen by the manager.
    kv = _PARAMETERS['kv_cache']
    return {
        'id': recipe_id,
        'name': name,
        'version': 1,
        'sources': {platform: _SOURCE + path for platform, path in zip(_NVIDIA_PLATFORMS, sources)},
        'min_vram_mib': MIN_VRAM_MIB,
        'model': _model(repo, revision, filename, sha256, size, alias),
        'parameters': _PARAMETERS,
        'args': [
            '-ngl', '999', '--fit', 'off',
            '-c', str(_PARAMETERS['context']),
            '-fa', 'on', '-ctk', kv, '-ctv', kv,
            '--parallel', str(_PARAMETERS['parallel']),
            '--jinja', '--no-mmproj',
            '--spec-type', 'draft-mtp,ngram-mod',
            '--spec-draft-n-max', str(_PARAMETERS['mtp']),
            '-b', '2048', '-ub', '2048',
            '--temp', '1.0', '--top-p', '0.95', '--top-k', '20', '--min-p', '0',
        ],
    }


def _macos_recipe():
    parameters = {
        'context': 32768,
        'parallel': 1,
        'kv_cache': 'q8_0',
        'reasoning_budget': 256,
        'reasoning_effort': 'none',
    }
    kv = parameters['kv_cache']
    return {
        'id': 'qwen35-9b-q4-k-m-32k-macos-v1',
        'name': 'Qwen3.5 9B Q4_K_M · 32K',
        'version': 1,
        'sources': {'macos': f'https://huggingface.co/{_MACOS_MODEL_REPO}/tree/{_MACOS_MODEL_REVISION}'},
        'memory_kind': 'unified',
        'min_memory_mib': MIN_UNIFIED_MEMORY_MIB,
        'model': _model(
            _MACOS_MODEL_REPO, _MACOS_MODEL_REVISION, 'Qwen3.5-9B-Q4_K_M.gguf',
            '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8', 5680522464, 'qwen35-9b',
        ),
        'parameters': parameters,
        'args': [
            '-c', str(parameters['context']), '-np', str(parameters['parallel']),
            '-ngl', 'auto', '--fit', 'on', '--jinja', '-fa', 'on', '-ctk', kv, '-ctv', kv,
            '--cache-ram', '0', '--reasoning', 'off',
            '--reasoning-budget', str(parameters['reasoning_budget']), '--reasoning-effort', parameters['reasoning_effort'],
        ],
    }


_FLASH_SOURCE = ('https://github.com/matacoder/3090-ai-recepts/blob/68dc8faf29396f6cd432ddd4427be41cc789d148/'
                 'findings/strata-flash-next.md#heretic-huihui-abliterated-v2')
_STRATA_VERSION = '0.2.24'
_FLASH_REPO, _FLASH_REVISION = 'unsloth/Qwen3.8-Flash-Next-GGUF', 'f5d175de2cf7f720d45d6064019a81fcf056e986'
_PATCH_REPO, _PATCH_REVISION = 'huihui-ai/Huihui-Qwen3.8-Flash-Next-abliterated-v2-GGUF', 'cbc7fba13f1939ac3fa42b18d77ccf43847d74ef'
_PATCH_FOLDER = 'patch-unsloth/patch-unsloth-all/'


def _file(repo, revision, path, sha256, size):
    return {'name': path.rsplit('/', 1)[-1], 'url': f'https://huggingface.co/{repo}/resolve/{revision}/{path}',
            'sha256': sha256, 'size': size}


def _flash_next_recipe():
    """Heretic Qwen3.8-Flash-Next 125B-A6B on one 24 GB NVIDIA card through Strata, 256K context.

    unsloth's UD-Q4_K_XL shards with huihui-ai's abliteration v2 patch (`--ablate-experts 2`, layers 0-48) applied
    in place by `gguf_patch.py`: the measured setup of the source, 96 tensors in shards 2 and 3.
    """
    shards = [
        _file(_FLASH_REPO, _FLASH_REVISION, f'UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-0000{index}-of-00004.gguf', sha, size)
        for index, sha, size in (
            (1, 'acc44040f74d0e55fb89c3967056cce5dbda1bcc52e909c3ba6fc72b5e9c0858', 10946618),
            (2, '45792ae869072d8229384c51c7c73dd959e191505252b41dd71852d9746f5ce4', 49720539552),
            (3, '8c76e79d444b16a663d9c8db54e585ed3b1da13eebd2619c37b0c355da803c82', 32803030176),
            (4, '5de8b5dbf89409acc39468decafd4a4a95b13c29d88a14b0356107897829ec36', 28800138432),
        )
    ]
    patch = {
        'file': _file(_PATCH_REPO, _PATCH_REVISION, _PATCH_FOLDER + 'Huihui-Qwen3.8-Flash-Next-abliterated-patch-all.gguf',
                      'f3a42f213edb9117fd7f3873e0b29a9a94033cb49b91e100e792f6344adec752', 3561572544),
        'key': _file(_PATCH_REPO, _PATCH_REVISION, _PATCH_FOLDER + 'Huihui-Qwen3.8-Flash-Next-abliterated-patch-all.gguf.key',
                     '2ed56e36f9a9c4f806d9fb48f5ef9e06ed5d1ab3b4f6b8ee31e19ef5b8ea9667', 64),
        'start_layer': 0, 'end_layer': 48,
        'expected': {shards[1]['name']: 57, shards[2]['name']: 39},
    }
    download = f'https://github.com/Niko1221/Strata/releases/download/v{_STRATA_VERSION}'
    control = 'strata-control-0.1.72-windows-x86_64.zip'
    return {
        'id': 'qwen38-flash-next-heretic-256k-v1',
        'name': 'Qwen3.8 Flash-Next Heretic · 256K',
        'version': 1,
        'engine': 'strata',
        'sources': {'windows': _FLASH_SOURCE},
        'min_vram_mib': MIN_VRAM_MIB,
        # Strata keeps the 26.8 GB engram table and the experts that miss the VRAM cache in RAM at 256K.
        'min_ram_mib': 120 * 1024,
        # The first start fetches Strata's engine and draft model and reads all 111 GB once.
        'start_minutes': 40,
        'model': {
            'repo': _FLASH_REPO, 'revision': _FLASH_REVISION, 'filename': shards[0]['name'], 'url': shards[0]['url'],
            # Strata names a custom build <family>-custom-<label> in /v1/models.
            'sha256': shards[0]['sha256'], 'label': 'flash-next-huihui-abliterated-v2',
            'alias': 'qwen3.8-flash-next-unsloth-custom-flash-next-huihui-abliterated-v2',
            'size': sum(item['size'] for item in shards), 'files': shards, 'patch': patch,
        },
        'runtime': {
            'name': 'Strata', 'version': _STRATA_VERSION, 'executable': 'strata.py',
            'artifacts': [{'name': control, 'url': f'{download}/{control}',
                           'sha256': 'fd3516d58f453055848348030e32d17ca063a93749c1b1eb8d252daa34c94af5', 'size': 62688052}],
        },
        'parameters': {'context': 262144, 'parallel': 1, 'drafting': 'dflash2'},
        # `strata launch` options; address, port, key, data folder and model folder are the manager's.
        'args': ['--context', '256k', '--vision', 'off', '--draft-vocab', 'cyrillic', '--tune', 'skip'],
    }


# Existing recipe IDs refer to immutable inputs. Publish changed inputs under a new ID.
_RECIPES = {
    recipe['id']: recipe
    for recipe in (
        # The first recipe of a platform is the one the page offers: on Windows, the source's default.
        seppia.qwen4_heretic(),
        seppia.qwen4(),
        basalt.qwen4_heretic(),
        basalt.qwen4(),
        basalt.flash_next(),
        _qwen_recipe(
            'qwen38-official-v1', 'Qwen3.8 27B', ('delegate/serve-llama.sh', 'delegate/serve-llama.ps1'),
            'lmstudio-community/Qwen3.8-27B-GGUF', '5a7da681f60570ab5b439a587e912d2e5eddb582',
            'Qwen3.8-27B-Q4_K_M.gguf',
            'e00082f779fa385cee8c68a3ec8833a75778cc87272240b942f74e0b8243e520',
            16810714336, 'qwen/qwen3.8-27b',
        ),
        _qwen_recipe(
            'qwen38-heretic-v1', 'Qwen3.8 27B Heretic', ('CONCLUSION.md', 'delegate/llm-mode.ps1'),
            '0bserverx/Qwen3.8-27B-Heretic-Abliterated-Uncensored-GGUF', 'ab8d7bd81d03117501e4da60cccdff4c80f0eea0',
            'RVN-Q4_K_M-multilingual-mtp.gguf',
            '8b20771570e85d1988aa3d1574698370a8b79f746eb02b96f25bf05c48f14b95',
            16998720992, 'qwen3.8-27b-heretic-abliterated-uncensored',
        ),
        _macos_recipe(),
        _flash_next_recipe(),
    )
}


def _runtime_for_platform(platform):
    try:
        return _RUNTIMES[platform]
    except (KeyError, TypeError):
        raise ValueError('Unknown local model platform') from None


def _for_platform(recipe, platform, runtime):
    public = deepcopy(recipe)
    # A recipe on another engine than llama.cpp brings its own runtime.
    public.update(platform=platform, runtime=deepcopy(recipe.get('runtime', runtime)), source=public.pop('sources')[platform])
    return public


def recipes(platform='linux'):
    runtime = _runtime_for_platform(platform)
    return [_for_platform(recipe, platform, runtime) for recipe in _RECIPES.values() if platform in recipe['sources']]


def get_recipe(recipe_id, platform='linux'):
    try:
        recipe = _RECIPES[recipe_id]
    except (KeyError, TypeError):
        raise ValueError('Unknown local model recipe') from None
    runtime = _runtime_for_platform(platform)
    if platform not in recipe['sources']:
        raise ValueError('Unknown local model recipe')
    return _for_platform(recipe, platform, runtime)
