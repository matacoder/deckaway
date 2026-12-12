"""Windows recipes served by Basalt: ildargiv's portable sm_86 build, its missing files and Python, and a model.

The menu of the source: Qwen4 heretic (the default, first), Qwen4, and Flash-Next for hard tasks. One model at a time.
"""
MIN_VRAM_MIB = 24000

_BASALT_SOURCE = ('https://github.com/matacoder/3090-ai-recepts/blob/807a6b6d9c3b4e37c91e8da2e2fb50f3444ce6e5/'
                  'findings/basalt.md')
_BASALT_REPO, _BASALT_TAG = 'ildargiv/basalt-3060-12gb', 'v0.6.2-sm86-win64-r2'
_BASALT_COMMIT = '0652bb27d5e3e84cc67dcd0e0e76ed940385108a'
_QWEN4_REPO, _QWEN4_REVISION = 'ildargiv/Qwen4-35B-A3B-Basalt-sm86-3060-12gb', '890c27e7dcb5e86f89834d975402dc44da2f47f7'
_PYTHON_VERSION = '3.13.17'
_MENU_SOURCE = ('https://github.com/matacoder/3090-ai-recepts/blob/70f70355b5b60d13222ab16dfa174c045ce3224b/'
                'findings/basalt.md')
_HERETIC_REPO, _HERETIC_REVISION = 'synthetic0x/Qwen4-35B-A3B-Heretic-GGUF', '92d5a6c6dd014ae2b13dfb5a29a1e192dcf483f5'
_FLASH_REPO, _FLASH_REVISION = 'jesdga/Qwen3.8-Flash-Next-Basalt', '04e6599c57eb043058f1514ce4491f0b730601f3'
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


# The GGUF -> .basalt converter of the same commit, for packs built on the computer (heretic Qwen4).
_BASALT_CONVERT = (
    ('tools/convert/arch/__init__.py', '0f1de38fc42b3caea3a2336c01d0b0a424cfd800bd41a0dfba619224ee99cc3a', 3819),
    ('tools/convert/arch/deepseek41.py', '90e0a3af0b817cd339847c28c1307e21d5083c996c7bb6b15f9d412f41ee6da3', 7493),
    ('tools/convert/arch/glm5next.py', 'b3b5618526a4f5ac2279fc26081d22bd2f189aa56dc259d8f2250a17f0ebb054', 8896),
    ('tools/convert/arch/hy4flash.py', '934bf700a9fa78eddbd5875932cf4c55a1ec9a766e604e2ae243f213639fb2f2', 6671),
    ('tools/convert/arch/qwen4exp.py', 'cd1601c2202467e9a8d556c287ffbe3b33b4138e329c8b4c223656c3eb6549bd', 6094),
    ('tools/convert/checkpoint.py', 'f69fc0e26156039b4a22c243da0e440d8391e04b9193669301873561e4af8e4d', 69140),
    ('tools/convert/checkpoint_deepseek41.py', '20beee86e2471c240980c2a40f7b94af16bd0fd1f164a84cfc532718a7694937', 34214),
    ('tools/convert/checkpoint_ernie55.py', '9d8f7f19585462c70eb5a13c4a87aa9a815ef9eb371c6ddd66590bc7a2290ef8', 40225),
    ('tools/convert/checkpoint_gemma4.py', '75c67f653bf2cf64742398b05dd146cbbe66fd16acb0d8c7a3be372e70ef473f', 46240),
    ('tools/convert/checkpoint_glm5next.py', '2c689fe925f2919a1ac40b25b96a8ad1f0a0ac31c964d37ce380ce3ec1aeeebf', 8365),
    ('tools/convert/checkpoint_inkling2.py', '8a9ccfdf9db483259aec29765a07f8b082e576cf42c997b94f128cfe41432243', 48730),
    ('tools/convert/checkpoint_qwen35.py', '59167f53a0d6f3b6c063b5d2948d87d1404e2dea26e549a1d185680c8684fb56', 53186),
    ('tools/convert/checkpoint_qwen35moe.py', 'cf9271ce6127dc6d069d139541c68830455f0ee1a4d148929b04eeffcd03b142', 9287),
    ('tools/convert/convert.py', '120b333b91d03e0ba9bfb6b913168a1929535d6120c14b35d6b98983ef2d8dfb', 83220),
    ('tools/convert/convert_args.py', 'c10e2b248fe44bbf36ed9bf006f74098cda503e75a3971d6ea9bc518fac6021f', 1177),
    ('tools/convert/dfly_attach.py', 'f9fcbed1d53783fa6764b814d6566a0efcf4851ec340d0a58abd7793465cd7a4', 6857),
    ('tools/convert/dspark_ernie55_attach.py', '582d180534884a3f9fbad1c710509e727a5f83198882f5e3d57bb5327a55e018', 26060),
    ('tools/convert/dspark_graft.py', '6573022b0593a4577ceae3246adb4114b5134401bfccd3034d53f4965fadf34e', 10902),
    ('tools/convert/exl3.py', 'a96b2e53d6722d20bd7a19ccb95719374efeb4f0969584f1efc1cdf0da676b33', 8938),
    ('tools/convert/exl3_checkpoint.py', 'ae2294edb820198795712752192160dfa7b74401707b8c54fdc1a241a4b6d0e3', 33499),
    ('tools/convert/fp4q_cuda.py', '17569d2191ce445eee6638c7e79a920051743441b3878e85e9280b02eb8d0b3b', 1548),
    ('tools/convert/glm5next_tiny_pack.py', 'a47dbf39248f5f50480a6f0d24afa1d5c6db0b846aaeb603313b7154816b9494', 3896),
    ('tools/convert/hc8.py', '638f66a9eaee9e0ac93e99d16a7eab812cb8a91d6745e64b9fe63ecb94fb1ef6', 6437),
    ('tools/convert/hy4flash_bf16.py', '685594117073c4d10bbd7075201393bac962a5c2705aa15c8a1b7a4262977406', 28295),
    ('tools/convert/inkling2_gguf.py', '177c46fc4fcd5b755f40fa5b836388cb9bcc43ebbe08efb18220c351706e9b4e', 24325),
    ('tools/convert/model_sections.py', '55440087ad5c0051b2f0220544ed40d5e7b4661877c2202a1e310359f77f2c45', 47414),
    ('tools/convert/mtp_fetch.py', 'b3a3aa559e60000fda9a263c9cf2fa8010adfda338feaedb62a19bc77363c58c', 15639),
    ('tools/convert/pack_vision.py', '0ae72b3c4ade5ee39f8dd923d664c8c0b28fb26332ceb86fdcad25651339db20', 3603),
    ('tools/convert/qwen-community-license-1.0.txt', '465dcafcac7d3542a0cfc150fc550e0b7228c22ee68c8f1f81db942e7c658cb4', 3220),
    ('tools/convert/qwen4moe_spec.py', '8cd39a48ae38e8ff648bf9c764325282602e6615bd2e09affaa36cb641cb0a45', 19663),
    ('tools/convert/verify_pack.py', 'b165bca9b10feb095cf30e353d16e53a1ff21b4f0a0c0d6dc43426ee74e29054', 14965),
)
_ENGINE = {'vram-reserve-mib': 700, 'ram-reserve-mib': 2048, 'expert-cache': 'auto', 'prefill': 8192, 'spec': 2}


def _hf(repo, revision, filename, sha256, size):
    return _artifact(f'https://huggingface.co/{repo}/resolve/{revision}/{filename}', sha256, size)


_QWEN4 = _hf(_QWEN4_REPO, _QWEN4_REVISION, 'Qwen4-35B-A3B-UD-Q4_K_M-MTP.basalt',
             '81a64183b78259e459b0ac6042ecff1fe9efe27b7b079921a935c9176a648b71', 36135836006)


def _runtime(missing=_BASALT_MISSING):
    download = f'https://github.com/{_BASALT_REPO}/releases/download/{_BASALT_TAG}'
    python = f'https://www.python.org/ftp/python/{_PYTHON_VERSION}/python-{_PYTHON_VERSION}-embed-amd64.zip'
    raw = f'https://raw.githubusercontent.com/{_BASALT_REPO}/{_BASALT_COMMIT}'
    return {
        'name': 'Basalt', 'version': '0.6.2-sm86', 'executable': 'basalt.exe', 'root': 'basalt-0.6.2-sm86-win64',
        'artifacts': [_artifact(f'{download}/basalt-0.6.2-sm86-win64-portable.zip',
                                'a95412397e02d84f60dc15c02755b8b574a29f6737d2fd64a61c75da0fd608a6', 79568028)],
        'python': {**_artifact(python, '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38', 11441267),
                   'pth': 'python313._pth'},
        'wheels': [_artifact(*wheel) for wheel in _BASALT_WHEELS],
        'files': [{**_artifact(f'{raw}/{path}', sha256, size), 'path': path} for path, sha256, size in missing],
    }


def _recipe(recipe_id, name, source, model, model_settings, limit, minutes, engine=_ENGINE, runtime=None, **model_extra):
    return {
        'id': recipe_id,
        'name': name,
        'version': 1,
        'engine': 'basalt',
        'sources': {'windows': source},
        'min_vram_mib': MIN_VRAM_MIB,
        'start_minutes': minutes,
        'model': {**model_extra, 'filename': model['name'], 'url': model['url'], 'sha256': model['sha256'],
                  'size': model['size'], 'files': [model]},
        'runtime': runtime or _runtime(),
        'parameters': {'context': model_settings['max-context'], 'parallel': limit, 'kv_cache': model_settings['kv'],
                       'mtp': engine['spec'], 'cached_conversations': model_settings['max-running']},
        # Written into Basalt's config at each start; model path, alias, address and port are the manager's.
        'basalt': {'model': model_settings, 'engine': engine, 'limit': limit},
        'args': [],
    }


def qwen4():
    """Qwen4-35B-A3B (MTP, UD-Q4_K_M) on one 24 GB Ampere card through ildargiv's sm_86 build of Basalt, 256K.

    The source measured 115-152 tok/s and ~5,200 tok/s prompt reading. `max-running` 8 keeps eight conversations in
    the KV cache between turns; the engine crashes with 4+ decodes at once, so `basalt_gate.py` admits 3.
    Loading takes ~30 s; the first answer warms the expert cache and captures CUDA graphs (~30 s more).
    """
    return _recipe('qwen4-35b-a3b-basalt-256k-v1', 'Qwen4 35B-A3B · Basalt · 256K', _BASALT_SOURCE, _QWEN4,
                   {'max-context': 262144, 'kv': 'int8', 'max-running': 8}, 3, 10,
                   repo=_QWEN4_REPO, revision=_QWEN4_REVISION, alias='qwen4-35b-a3b-basalt')


def qwen4_heretic():
    """The same Qwen4 without refusals (XSTest unsafe: 6 of 40 refused, the official pack 40), slightly faster.

    No such pack is published for sm_86: the computer converts synthetic0x's heretic GGUF with Basalt's converter,
    taking the MTP head byte for byte from the official pack (`--sections-from`); the result is pinned. The GGUF has
    40 blocks without MTP, so the engine asks for the 40x256 expert profile, the shipped 41x256 one under that name.
    """
    pack = {'name': 'Qwen4-35B-A3B-Heretic-Q4_K_M-MTP.basalt', 'url': '',
            'sha256': '7d5fc571b7a09a22f414c78e8f2832e14217f18107009684c6b4e9282efc8dd1', 'size': 37515665304}
    gguf = _hf(_HERETIC_REPO, _HERETIC_REVISION, 'Qwen4-35B-A3B-Heretic-Q4_K_M.gguf',
               '412000bbbca3f164ba0912a88ee0b6e24758221f40274ca7c73871738c2276d5', 36007915232)
    runtime = {**_runtime(_BASALT_MISSING + _BASALT_CONVERT),
               'profiles': [{'from': 'qwen4exp-41x256.prof', 'to': 'qwen4exp-40x256.prof'}]}
    build = {'source': gguf, 'base': _QWEN4, 'name': 'Qwen4-35B-A3B-Heretic-Q4_K_M-MTP',
             'args': ['--compat-bf16', '--workers', '8']}
    return _recipe('qwen4-35b-a3b-heretic-basalt-256k-v1', 'Qwen4 35B-A3B Heretic · Basalt · 256K', _MENU_SOURCE, pack,
                   {'max-context': 262144, 'kv': 'int8', 'max-running': 8}, 3, 10, runtime=runtime,
                   repo=_HERETIC_REPO, revision=_HERETIC_REVISION, alias='qwen4-35b-a3b-heretic-basalt', build=build)


def flash_next():
    """Qwen3.8-Flash-Next UD-IQ4_XS for hard tasks: 58-71 tok/s, experts resident in RAM (~95 GB free needed).

    Parallel requests crash its engine, so the gate admits one; four conversations stay cached.
    """
    pack = _hf(_FLASH_REPO, _FLASH_REVISION, 'Qwen3.8-FN-UD-IQ4_XS.basalt',
               'e277c4326319f578b4095aecef2eb3c18efa58e01d7249af63570835ba8a9850', 97645345884)
    engine = {**_ENGINE, 'ram-reserve-mib': 4096, 'resident-experts': True}
    return _recipe('qwen38-flash-next-basalt-256k-v1', 'Qwen3.8 Flash-Next · Basalt · 256K', _MENU_SOURCE, pack,
                   {'max-context': 262144, 'kv': 'int8', 'max-running': 4}, 1, 20, engine=engine,
                   repo=_FLASH_REPO, revision=_FLASH_REVISION, alias='qwen3.8-flash-next-basalt')
