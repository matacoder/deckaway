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


_BASALT_SOURCE = ('https://github.com/matacoder/3090-ai-recepts/blob/807a6b6d9c3b4e37c91e8da2e2fb50f3444ce6e5/'
                  'findings/basalt.md')
_BASALT_REPO, _BASALT_TAG = 'ildargiv/basalt-3060-12gb', 'v0.6.2-sm86-win64-r2'
_BASALT_COMMIT = '0652bb27d5e3e84cc67dcd0e0e76ed940385108a'
_QWEN4_REPO, _QWEN4_REVISION = 'ildargiv/Qwen4-35B-A3B-Basalt-sm86-3060-12gb', '890c27e7dcb5e86f89834d975402dc44da2f47f7'
_PYTHON_VERSION = '3.13.17'
# The portable zip lacks these files of its own tag: without them the server cannot check the model or read the
# tokenizer, and MTP refuses to start. Fetched byte-exact from the tag's commit (the source's `fix-portable.ps1`).
_BASALT_MISSING = (
    ('data/draft-vocab/inkling2-dflash2.txt', '9ce268b85ee6d3945e82093130a7c26c2640e379dd550df090f15dc3362ca655', 211435),
    ('data/profiles/deepseek41-40x384-dspark.prof', 'c19861de959fc354187296dfe07f14524781ca712d7a001610c7e71206294bcd', 3092),
    ('data/profiles/deepseek41-40x384.prof', '4acb3b1defb9a2fc791b7e6a0a86fbec69577903b7df76bcca36e9375bce87c4', 122900),
    ('data/profiles/ernie55-43x512.prof', 'bb9367143ed6927f9924ff7bf387b36e55cf1e1f5f58482746406a4cfc2b20c7', 172052),
    ('data/profiles/gemma4-30x128.prof', 'eb1f78ecc5a71ecc2fa428b325ce0216f37d6655fa519b817b2cedf8eaf2bbe1', 30740),
    ('data/profiles/hy4flash-42x512.prof', 'f7d4d6ab6e3cc8dba31eea198428f2689746c0b00207603e2bb3d38711a8528a', 167956),
    ('data/profiles/inkling2-24x128.prof', 'f0d72a1007201453f91fe3c687476dd48e82450bb408654e00b5f8d0c70291de', 24596),
    ('data/profiles/qwen4exp-41x256.prof', 'bcefd99cd398ce35a8ca88db25bb6dc51027aa7fbb75e0968984f90eccf56b02', 81940),
    ('data/profiles/qwen4exp-48x512.prof', 'c31d790ae2274ad370e5181e680dd6b65c404bf393a3f6d7d8d5f05afd1feb50', 196628),
    ('tools/batch_identity.py', 'e3767ede3e992d098e17ee7ed4817abf1004d27b8347bd5ba0ea47771a063dcb', 7915),
    ('tools/build_site.py', 'ed18feabb074c11900c12fa987737c5dc87daefaa07433c9d23f9181ae01b939', 59210),
    ('tools/check_benchmarks.py', '3ab665b0cf07e8706eafb262efa0bb2fbe5ad13b31a5f35519e89e86c3a3db15', 14891),
    ('tools/check_isa_isolation.py', '9587d27db6cbf70692028f35174ae7cb9c10a4ded2851a12dc727ed6ac37ed53', 3913),
    ('tools/check_model_layering.py', 'b7b32d24c354c1f20054cf8324aa8f543db1560d443eec916fc891b3ec08b5b7', 5014),
    ('tools/code_review.py', '5a2fdf10def900196f7ca57fb8a19a2b62dacafe8443506895adca7adcd10e7e', 20995),
    ('tools/community_apply.py', 'aca4d1c512c210322b80225b349f372c66f07c079fc44dc19f8a5583f5bf9b55', 2539),
    ('tools/community_calibrate.py', '4f7203bd7f6df0911351132fa48432086101a77b89ebc1d29c137ef26f713703', 4624),
    ('tools/community_gate.py', 'c0e4370b75ca3a407ade6872feca891343dfb319350a0e9e2959c85a593a711f', 13802),
    ('tools/community_sync.py', '311afb54b421e88f9018a5a2892f8f9022a751daa611b6772c9c69c89e17302e', 9853),
    ('tools/gguf_reader.py', '640f009d061dc5faf80ddd86fa90eb94b2c8058593ba69d551ce8834ddda0bd4', 6709),
    ('tools/gguf_writer.py', '6c32b768161538489b3e7a28d470a2a5de4dcb2d36e2192d20dbb6703a14fede', 9808),
    ('tools/ggufq.py', '18f6de079774a0ad4ec16cc1158e85a700449a3311d90d2364199023cd942e33', 53952),
    ('tools/gpu_identity.py', '11da324f8bf79f5a125b86acdb608837d2e5833d5e8cff6cf1343d13e021cd8c', 5389),
    ('tools/greedy_identity.py', '89c18d0aac8c6919a8b32f312419243af1a67923658bf602206058a17b6655d0', 6709),
    ('tools/iq_fixture.py', 'f280128b5bcea6c0f2d29736c0a2ec44bf927b467df7004f58c3a69e210ea0a9', 6922),
    ('tools/koboldcpp_sampler_reference.py', '4ba18ab709cc65a7d36fbb147248e605848ec0068bf89ead204ac769c25db382', 13721),
    ('tools/llm_review.py', '0da8d4085ac0f385f9e12b5ae32a66301dd9371472eb47da70d55ce74fb0fb8b', 10549),
    ('tools/model_file.py', '0044747b14079718921445d52ab8fc63926114cc0ad682ed7bce872b2270710c', 12612),
    ('tools/package_release.py', '8414a4656cddbaa62022feb8403686ee50b94f2af0ed1228a2444c39daaa96a2', 4255),
    ('tools/patch_ko_draft_vocab.py', '4a0f648a476ed89ce5745602f8829d2317113596af8ab3f161856b76e0e1a6cc', 6552),
    ('tools/ppl_gate.py', '2d6cd28dafec3826f6be28c9526fc6ee30c7227165a8a150ec8b9cded78c14b5', 18675),
    ('tools/run_benchmarks.py', '0a3b6223187c922d4f8d43495de6ec9c64bea4f36c8fa649602c06448ce20e37', 22348),
    ('tools/serve_soak.py', '800325f3df9ac9ccaa223f590cdec0450d91250fd6f1dd7ab74b2b62c9c086f0', 17871),
    ('tools/tokenizer.py', '22dffb965c44b76e83983d999c6aba0c6a9d778da058011f942dbd1de07982f6', 20823),
    ('tools/zero_doorbell_check.py', 'f957b6b55e87df701ee693afa50b04ea0c5155c5ac89177ffaa4d1e67485f883', 5117),
)
# The server's requirements.txt for Python 3.13, tqdm's colorama on Windows and the CUDA 13 libraries the engine
# loads (cuBLAS, NVRTC). Unpacked into the release's embedded Python, never installed by pip.
_BASALT_WHEELS = (
    ('https://files.pythonhosted.org/packages/f3/ec/100f2b1794ede74a9b3d7ec6b9736927f56713414c1dfe19ab6c383494bf/numpy-2.5.3-cp313-cp313-win_amd64.whl',
     '71cad2b2a7451ab79d8f5e71b453485b6775963d5cf794179144a7463fe6e8ec', 12560965),
    ('https://files.pythonhosted.org/packages/62/a1/3d680cbfd5f4b8f15abc1d571870c5fc3e594bb582bc3b64ea099db13e56/jinja2-3.1.6-py3-none-any.whl',
     '85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67', 134899),
    ('https://files.pythonhosted.org/packages/05/73/c4abe620b841b6b791f2edc248f556900667a5a1cf023a6646967ae98335/markupsafe-3.0.3-cp313-cp313-win_amd64.whl',
     '9a1abfdc021a164803f4d485104931fb8f8c1efd55bc6b748d2f5774e78b62c5', 15113),
    ('https://files.pythonhosted.org/packages/cd/fd/5c85fa6cfb8e034080bda5a72fa0a4df2b7777a35eb7e73c2799c2adda7a/regex-2026.9.10-cp313-cp313-win_amd64.whl',
     '20e8bfb07ad79a282f8b95b56fe67f9750b1b7f775724e4ba1f23cb296115ce4', 277894),
    ('https://files.pythonhosted.org/packages/97/c9/39d5b874e8b28845e4ec2202b5da735d0199dbe5b8fb85f91398814a9a46/pyyaml-6.0.3-cp313-cp313-win_amd64.whl',
     '79005a0d97d5ddabfeeea4cf676af11e647e41d81c9a7722a193022accdb6b7c', 154090),
    ('https://files.pythonhosted.org/packages/a7/03/921a3d3c75785aca9ebfbfcabfbc3a1be12e2ab5265deb026d55a5a3f83e/tqdm-4.70.1-py3-none-any.whl',
     'c293e525e6fef9c20e8728fd4612df02a0aa31bb5fe91ecd93e123b1b7bffa73', 80199),
    ('https://files.pythonhosted.org/packages/d1/d6/3965ed04c63042e047cb6a3e6ed1a63a35087b6a609aa3a15ed8ac56c221/colorama-0.4.6-py2.py3-none-any.whl',
     '4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6', 25335),
    ('https://files.pythonhosted.org/packages/a6/9b/7a58e61d62be561da3a356fe2384d4059a6345fc130e23ef1c36a5b81d24/pillow-12.3.0-cp313-cp313-win_amd64.whl',
     '1cca606cd25738df4ed873d5ad46bbdb3d83b5cbca291f6b4ff13a4df6b0bbe8', 7239691),
    ('https://files.pythonhosted.org/packages/d5/a9/ae11deef21eaac5113f8c3848da1c42423b7abeca0abc349bfec7abf4c4e/pypdf-7.0.1-py3-none-any.whl',
     '6131b764b046282357037309e7ef2a1b7679d4a5c53eed3db2bfbf7c673ddc2b', 416136),
    ('https://files.pythonhosted.org/packages/b4/90/e2159492b5426be0c1fef7acba807a03511f97c5f86b3caeda6ad92351a7/psutil-7.2.2-cp37-abi3-win_amd64.whl',
     'eb7e81434c8d223ec4a219b5fc1c47d0417b12be7ea866e24fb5ad6e84b3d988', 137737),
    ('https://files.pythonhosted.org/packages/a9/c8/1cffcc871945b15f841dc38b0667cc9c47581e355765f6a334e5718bdf5f/nvidia_cublas-13.11.0.59-py3-none-win_amd64.whl',
     'd588500dea1bbb55139862456cfb9d869c984ffd408a28f04351a47f19eec3b0', 382714188),
    ('https://files.pythonhosted.org/packages/9c/ee/fe8d7ad2c5b1622f468679ac61f2d45e046c93e9c53db5a22e8049ce1a02/nvidia_cuda_nvrtc-13.5.79-py3-none-win_amd64.whl',
     '2c0103d6359b7e4cc772545e61cc0e0c7eb2cc5c20065bd6439293f20eea969f', 50215425),
)


def _artifact(url, sha256, size):
    return {'name': url.rsplit('/', 1)[-1], 'url': url, 'sha256': sha256, 'size': size}


def _basalt_recipe():
    """Qwen4-35B-A3B (MTP, UD-Q4_K_M) on one 24 GB Ampere card through ildargiv's sm_86 build of Basalt, 256K.

    The source measured 115-152 tok/s and ~5,200 tok/s prompt reading. `max-running` 8 keeps eight conversations in
    the KV cache between turns; the engine crashes with 4+ decodes at once, so `basalt_gate.py` admits 3.
    """
    model = _artifact(f'https://huggingface.co/{_QWEN4_REPO}/resolve/{_QWEN4_REVISION}/Qwen4-35B-A3B-UD-Q4_K_M-MTP.basalt',
                      '81a64183b78259e459b0ac6042ecff1fe9efe27b7b079921a935c9176a648b71', 36135836006)
    download = f'https://github.com/{_BASALT_REPO}/releases/download/{_BASALT_TAG}'
    python = f'https://www.python.org/ftp/python/{_PYTHON_VERSION}/python-{_PYTHON_VERSION}-embed-amd64.zip'
    raw = f'https://raw.githubusercontent.com/{_BASALT_REPO}/{_BASALT_COMMIT}'
    return {
        'id': 'qwen4-35b-a3b-basalt-256k-v1',
        'name': 'Qwen4 35B-A3B · Basalt · 256K',
        'version': 1,
        'engine': 'basalt',
        'sources': {'windows': _BASALT_SOURCE},
        'min_vram_mib': MIN_VRAM_MIB,
        # Loading takes ~30 s; the first answer warms the expert cache and captures CUDA graphs (~30 s more).
        'start_minutes': 10,
        'model': {'repo': _QWEN4_REPO, 'revision': _QWEN4_REVISION, 'filename': model['name'], 'url': model['url'],
                  'sha256': model['sha256'], 'size': model['size'], 'alias': 'qwen4-35b-a3b-basalt', 'files': [model]},
        'runtime': {
            'name': 'Basalt', 'version': '0.6.2-sm86', 'executable': 'basalt.exe', 'root': 'basalt-0.6.2-sm86-win64',
            'artifacts': [_artifact(f'{download}/basalt-0.6.2-sm86-win64-portable.zip',
                                    'a95412397e02d84f60dc15c02755b8b574a29f6737d2fd64a61c75da0fd608a6', 79568028)],
            'python': {**_artifact(python, '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38', 11441267),
                       'pth': 'python313._pth'},
            'wheels': [_artifact(*wheel) for wheel in _BASALT_WHEELS],
            'files': [{**_artifact(f'{raw}/{path}', sha256, size), 'path': path} for path, sha256, size in _BASALT_MISSING],
        },
        'parameters': {'context': 262144, 'parallel': 3, 'kv_cache': 'int8', 'mtp': 2, 'cached_conversations': 8},
        # Written into Basalt's config at each start; model path, alias, address and port are the manager's.
        'basalt': {
            'model': {'max-context': 262144, 'kv': 'int8', 'max-running': 8},
            'engine': {'vram-reserve-mib': 700, 'ram-reserve-mib': 2048, 'expert-cache': 'auto', 'prefill': 8192, 'spec': 2},
            'limit': 3,
        },
        'args': [],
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
        _flash_next_recipe(),
        _basalt_recipe(),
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
