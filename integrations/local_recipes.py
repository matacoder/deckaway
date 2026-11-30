"""Versioned local inference recipes shipped with DeckAway."""
from copy import deepcopy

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


# Existing recipe IDs refer to immutable inputs. Publish changed inputs under a new ID.
_RECIPES = {
    recipe['id']: recipe
    for recipe in (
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
    )
}


def _runtime_for_platform(platform):
    try:
        return _RUNTIMES[platform]
    except (KeyError, TypeError):
        raise ValueError('Unknown local model platform') from None


def _for_platform(recipe, platform, runtime):
    public = deepcopy(recipe)
    public.update(platform=platform, runtime=deepcopy(runtime), source=public.pop('sources')[platform])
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
