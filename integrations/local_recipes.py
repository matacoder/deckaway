"""Versioned local inference recipes shipped with DeckAway."""
from copy import deepcopy

MIN_VRAM_MIB = 24000

_SOURCE = 'https://github.com/matacoder/3090-ai-recepts/blob/893209d5141406458fb8940fb2a5488c6235898f/'
_RUNTIME_VERSION = 'b12847'
_RUNTIME_DOWNLOAD = f'https://github.com/ggml-org/llama.cpp/releases/download/{_RUNTIME_VERSION}'


def _runtime(executable, files):
    return {
        'version': _RUNTIME_VERSION,
        'executable': executable,
        'artifacts': [
            {'name': name, 'url': f'{_RUNTIME_DOWNLOAD}/{name}', 'sha256': sha256, 'size': size}
            for name, sha256, size in files
        ],
    }


_RUNTIMES = {
    'linux': _runtime('llama-server', (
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
    'windows': _runtime('llama-server.exe', (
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
}
_PARAMETERS = {
    'context': 131072,
    'parallel': 1,
    'kv_cache': 'q8_0',
    'mtp': 6,
    'ngram': True,
}


def _qwen_recipe(recipe_id, name, sources, repo, revision, filename, sha256, size, alias):
    # Model location, API bind, port, alias and authentication are chosen by the manager.
    kv = _PARAMETERS['kv_cache']
    return {
        'id': recipe_id,
        'name': name,
        'version': 1,
        'sources': dict(zip(_RUNTIMES, sources)),
        'min_vram_mib': MIN_VRAM_MIB,
        'model': {
            'repo': repo,
            'revision': revision,
            'filename': filename,
            'sha256': sha256,
            'size': size,
            'url': f'https://huggingface.co/{repo}/resolve/{revision}/{filename}',
            'alias': alias,
        },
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
    )
}


def _for_platform(recipe, platform):
    try:
        runtime = _RUNTIMES[platform]
    except (KeyError, TypeError):
        raise ValueError('Unknown local model platform') from None
    public = deepcopy(recipe)
    public.update(platform=platform, runtime=deepcopy(runtime), source=_SOURCE + public.pop('sources')[platform])
    return public


def recipes(platform='linux'):
    return [_for_platform(recipe, platform) for recipe in _RECIPES.values()]


def get_recipe(recipe_id, platform='linux'):
    try:
        recipe = _RECIPES[recipe_id]
    except (KeyError, TypeError):
        raise ValueError('Unknown local model recipe') from None
    return _for_platform(recipe, platform)
