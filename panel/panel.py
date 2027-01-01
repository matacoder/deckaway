#!/usr/bin/env python3
"""Web panel for Claude Code sessions in tmux (runs as the dev user).

- Login form (PANEL_USER / PANEL_PASSWORD) -> signed HttpOnly cookie on everything else
- /t/...  is proxied (incl. websocket) to ttyd listening on a private unix socket
- tmux sessions are named cc-<name>; each stores its Claude session id in @cc_sid
- sessions are persisted to ~/.config/cc-panel/sessions.json and restored after a reboot
"""
import base64
import binascii
from contextlib import contextmanager, nullcontext
import dataclasses
import gzip
import hashlib
import hmac
import ipaddress
import json
import os
import re
import shutil
import shlex
import select
import signal
import socket
import ssl
import sqlite3
import urllib.request
import urllib.error
import subprocess
import sys
import threading
import time
import traceback
import uuid
from html import escape as escape_html
from urllib.parse import parse_qs, quote, unquote, urlencode
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
import updater
import session_hook as kimi_config

TAILNET = ipaddress.ip_network("100.64.0.0/10")


def usable_bind_host(host, run=subprocess.run):
    """A Tailscale re-login can give the node a new 100.x address; the panel would then fail to bind and
    restart forever, locking a remote user out. Only a Tailscale address is re-resolved, and only to the
    node's current Tailscale address, so the panel is never exposed more widely than configured."""
    try:
        with socket.socket() as probe:
            probe.bind((host, 0))
        return host
    except OSError:
        pass
    try:
        if ipaddress.ip_address(host) not in TAILNET:
            return host
        found = run(["tailscale", "ip", "-4"], input="", capture_output=True, text=True, timeout=5).stdout.split()
    except (ValueError, OSError, subprocess.SubprocessError):
        return host
    current = next((a for a in found if a.count(".") == 3 and ipaddress.ip_address(a) in TAILNET), None)
    if current:
        print(f"BIND_HOST {host} is no longer an address of this machine; using Tailscale's {current}. "
              "Re-run the installer (sudo ./update.sh) to store it.", flush=True)
        return current
    return host


NATIVE_WINDOWS = os.name == "nt"
native_terminal = None

BIND_HOST = usable_bind_host(os.environ.get("BIND_HOST", "127.0.0.1"))
BIND_PORT = int(os.environ.get("BIND_PORT", "8790"))
PANEL_USER = os.environ.get("PANEL_USER", "dev")
PANEL_PASSWORD = os.environ["PANEL_PASSWORD"]
TTYD_SOCK = None if NATIVE_WINDOWS else os.environ.get("TTYD_SOCK", f"/run/user/{os.getuid()}/cc-ttyd.sock")
PROJECTS = os.path.expanduser(os.environ.get("PROJECTS_DIR", "~/dev"))
TMUX_COMMAND = [os.environ.get("AGENT_DECK_PSMUX", "psmux.exe") if NATIVE_WINDOWS else "tmux"] + (["-L", os.environ["TMUX_SOCKET_NAME"]] if os.environ.get("TMUX_SOCKET_NAME") else [])
TMUX_PROCESS = {"creationflags": subprocess.CREATE_NO_WINDOW} if NATIVE_WINDOWS else {}
PREFIX = "cc-"
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
PROJ_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
GIT_RE = re.compile(r"^(https://|ssh://|git@)[\w.@:/~+-]+$")
BRANCH_RE = re.compile(r"^[\w][\w./-]{0,63}$")
# requests from these networks are a local reverse proxy (e.g. Traefik in Docker): trust X-Forwarded-*
TRUSTED_PROXIES = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
if os.environ.get("AGENT_DECK_CONTAINER"):
    # Every client of a container arrives from Docker's or Podman's gateway (172.x, 10.0.2.2): trusting
    # X-Forwarded-For there would let anyone pick their own address and dodge the per-IP login limit.
    TRUSTED_PROXIES = [ipaddress.ip_network(n.strip()) for n in os.environ.get("AGENT_DECK_TRUSTED_PROXIES", "").split(",") if n.strip()]
COOKIE = "cc_auth"
COOKIE_DAYS = 90
MAX_IMAGE_BYTES = 200 * 1024 * 1024
MAX_FILE_BYTES = 200 * 1024 * 1024
UPLOAD_DIR = os.path.expanduser("~/.config/cc-panel/uploads")
ATTACHMENT_RE = re.compile(r"^[0-9a-f]{32}(?:\.(png|jpg|webp|gif)|--[A-Za-z0-9_.-]{1,100})$")
HERE = os.path.dirname(os.path.abspath(__file__))
# Source packages live next to panel/; installed packages live inside the runtime.
if os.path.isdir(os.path.join(os.path.dirname(HERE), "integrations")):
    sys.path.insert(0, os.path.dirname(HERE))
try:
    import locales
    if not {'en', 'ru'} <= {item['code'] for item in locales.available()}:
        locales = None
except ModuleNotFoundError:
    locales = None  # Legacy updaters repair the optional catalog package on the next run.
DEFAULT_LANGUAGE = os.environ.get("PANEL_LANGUAGE", "en")
try:
    from integrations.questions import parse_question, transcript_questions, matches_screen, on_screen, screen_form, QuestionNotReady
    from integrations.telegram import Telegram
except ModuleNotFoundError:
    Telegram = None  # A pre-0.7 updater installs core files first; its next run repairs packages.
try:
    from integrations.lmstudio import LMStudio
    from integrations.relay import Relay
except ModuleNotFoundError:
    LMStudio = None

from integrations.names import unique_name
from integrations import macos_metrics
from integrations import private_files
from integrations.sign_outs import SignOuts
from integrations.decks import RemoteDecks, UnavailableDecks, remote_path, terminal_query_ok
from integrations.preferences import ProjectDirectory, NetworkSettings
project_directory = ProjectDirectory(os.path.expanduser('~'), PROJECTS)


network_settings = NetworkSettings(os.path.expanduser('~'))
_decks_dir = os.path.expanduser('~/.config/cc-panel/integrations')
try:
    remote_decks = RemoteDecks(_decks_dir, f'http://{BIND_HOST}:{BIND_PORT}', lambda: own_instance())
except (OSError, ValueError) as _error:
    # A broken connection list must not take the whole panel down; the file is left untouched.
    _decks_message = (f'DeckAway connections are disabled: {os.path.join(_decks_dir, "decks.json")} '
                      f'could not be loaded ({_error}). Fix or remove this file (it must be a regular JSON object '
                      'file, not a symlink) and restart cc-panel.')
    print(_decks_message, flush=True)
    remote_decks = UnavailableDecks(_decks_message)
from integrations.gateway import Gateway
from integrations import lan
from integrations import deck_transport, tunnel, tunnel_client
tunnel_hub = deck_transport.TUNNELS = tunnel.Hub()
tunnel_invites = tunnel.Invites()
if isinstance(remote_decks, RemoteDecks):
    remote_decks.sync_tunnels()
_tunnel_local, _tunnel_at = tunnel_client.local_panel(BIND_HOST, BIND_PORT)
tunnel_links = tunnel_client.Client(os.path.expanduser('~/.config/cc-panel/tunnel.json'), lambda: _tunnel_local)
from integrations import near
from integrations import agents as cli_agents
from integrations import pictures
from integrations import pages
from integrations import direct
from integrations import remote_models
from integrations import usage as usage_limits
gateway = Gateway(lambda: remote_decks)  # Looked up on each call: the service can be replaced.


_lmstudio = None
_local_now = None
_model_relay = None
_lm_lock = threading.RLock()
_local_inference, _local_service_lock = None, threading.Lock()
_local_switch_lock = threading.RLock()
_local_requests = {}
_model_seats = {}  # Only on the provider. A disconnected controller loses its reservation after two missed heartbeats.


def model_busy(identity):
    with _local_switch_lock:
        return bool(_local_requests.get(identity)) or _model_seats.get(identity, ('', 0))[1] > time.monotonic()


def reserve_model(identity, action, key):
    from integrations.local_worker import HEARTBEAT_TTL, WorkerError
    with _local_switch_lock:
        now = time.monotonic()
        if action == 'take':
            if model_busy(identity):
                raise WorkerError(429, 'Model busy')
            if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
                raise WorkerError(400, 'Invalid lease key')
        else:
            token, expires = _model_seats.get(identity, ('', 0))
            if expires <= now or not isinstance(key, str) or not hmac.compare_digest(token.encode(), key.encode()):
                raise WorkerError(409, 'Lease expired')
            if action == 'close':
                del _model_seats[identity]
                return ''
            if action != 'heartbeat':
                raise WorkerError(400, 'Unknown lease action')
        _model_seats[identity] = key, now + HEARTBEAT_TTL
        return ''


@contextmanager
def exclusive_worker(profile):
    from integrations.local_worker import WorkerError
    paired = profile.get('paired_model')

    key = os.urandom(32).hex()

    def request(action):
        if not paired:
            return reserve_model(profile['id'], action, key)
        deadline = time.monotonic() + 15
        for attempt in range(3):
            payload = {'model': paired['model'], 'action': action}
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                with remote_decks.open_model(paired, '/lease', payload, timeout=remaining, lease_key=key) as response:
                    if response.status == 409 and action == 'heartbeat':
                        # A restarted provider forgot us. A new take still checks for other owners.
                        action = 'take'
                        continue
                    if response.status != 200:
                        raise WorkerError(response.status, 'Model lease refused')
                    return
            except WorkerError:
                raise
            except (OSError, ValueError, KeyError) as error:
                if getattr(error, 'status', None) == 503 and attempt == 0:
                    continue  # open_model dropped an expired sign-in cookie.
                raise WorkerError(getattr(error, 'status', 503), 'Model lease unavailable') from None
        raise WorkerError(503, 'Model lease timed out')

    request('take')
    try:
        with model_request(profile):
            yield lambda: request('heartbeat')
    finally:
        try:
            request('close')
        except WorkerError:
            pass  # The provider expires an abandoned reservation.

_local_harness_lock = threading.Lock()
_local_search, _local_search_lock = None, threading.Lock()


_providers, _providers_lock = None, threading.Lock()


def provider_store():
    """One instance: its lock is what keeps two saves from losing one."""
    global _providers
    from integrations.providers import Providers
    with _providers_lock:
        if _providers is None:
            _providers = Providers(os.path.expanduser('~/.config/cc-panel/providers.json'))
        return _providers


_voice, _voice_lock = None, threading.Lock()


def voice_service():
    global _voice
    from integrations.voice import Voice
    with _voice_lock:
        if _voice is None:
            _voice = Voice()
        return _voice


_windows, _windows_lock = None, threading.Lock()


def windows_service():
    global _windows
    from integrations.windows import Windows
    with _windows_lock:
        if _windows is None:
            _windows = Windows()
        return _windows


def action_provider_save(d):
    return {"id": provider_store().save(d), "providers": provider_store().public()}


def action_provider_remove(d):
    provider_store().remove(d.get("id"))
    return {"providers": provider_store().public()}


def model_service():
    global _lmstudio, _model_relay
    if LMStudio is None:
        raise ValueError('LM Studio components are not installed; update the panel')
    with _lm_lock:
        if _lmstudio is None:
            directory = os.path.expanduser('~/.config/cc-panel/integrations')
            profiles = LMStudio(directory)
            relay = Relay(directory, profiles, claim=model_request,
                                 open_remote=lambda *args, **kwargs: remote_decks.open_model(*args, **kwargs),
                                 worker_profiles=worker_profiles, worker_resolve=worker_resolve, limits=agent_limits)
            relay.workers.exclusive = exclusive_worker
            _lmstudio, _model_relay = profiles, relay
    return _lmstudio


def agent_limits():
    """The day's plan over this computer's subscriptions and local models, from the cached limits the page uses."""
    from integrations import limits_plan
    try:
        local = _model_relay.workers.list()['models'] if _model_relay and _model_relay.workers else []
    except (ValueError, OSError):
        local = []
    return {'computer': network_settings.get()['name'] or socket.gethostname(), **limits_plan.plan(usage(), local)}


def local_model_platform():
    from integrations.windows import in_wsl
    if NATIVE_WINDOWS or in_wsl():
        return 'windows'
    return 'macos' if sys.platform == 'darwin' else 'linux'


def local_model_service():
    global _local_inference
    with _local_service_lock:
        if _local_inference is None:
            directory = os.path.expanduser('~/.config/cc-panel/local-inference')
            options = {'switch_lock': _local_switch_lock, 'unregister': unregister_local_model}
            platform = local_model_platform()
            if platform == 'windows':
                from integrations.local_windows import WindowsLocalInference as Manager
                options['windows'] = windows_service()
            elif platform == 'macos':
                from integrations.local_macos import MacLocalInference as Manager
            else:
                from integrations.local_inference import LocalInference as Manager
            _local_inference = Manager(directory, register_local_model, model_profile_in_use, **options)
        return _local_inference


def local_search_service():
    global _local_search
    from integrations.local_search import LocalSearch
    with _local_search_lock:
        if _local_search is None:
            _local_search = LocalSearch(os.path.expanduser('~/.config/cc-panel/local-search'))
        return _local_search


def action_install_docker_desktop(data):
    from integrations.local_search import docker_desktop_command
    if not NATIVE_WINDOWS:
        raise ValueError('Docker Desktop is installed from native Windows')
    docker = local_search_service().status()['docker']
    if docker['installed']:
        raise ValueError('Docker Desktop is already installed')
    if not docker['hyper_v']:
        raise ValueError('Docker Desktop needs a Windows edition with Hyper-V for this setup')
    name = 'install-docker-desktop'
    with _local_harness_lock:
        if not session_exists(name):
            run_in_session(name, docker_desktop_command())
    return {'session': name}


def register_local_model(release_id, name, url, model, key, context):
    return model_service().register_managed(release_id, name, url, model, key, context)


def unregister_local_model(release_id, profile_id):
    model_service().remove_managed(release_id, profile_id)


def model_profile_in_use(identity):
    with _local_switch_lock:
        return model_busy(identity) or any(
            isinstance(source := session.get('source'), dict) and source.get('profile') == identity
            for session in list_sessions() + list((load_state().get('sessions') or {}).values()))


def local_profile_available(profile, connected=None):
    if descriptor := profile.get('paired_model'):
        try:
            remote_models.selected_model(remote_decks, descriptor)
            return True
        except (OSError, ValueError):
            return False
    if not profile.get('managed_release'):
        return True
    try:
        options = {'connected': connected} if connected is not None and sys.platform == 'darwin' else {}
        return local_model_service().available(profile['id'], managed=True, **options)
    except (ImportError, OSError, ValueError):
        return False


@contextmanager
def model_request(profile):
    descriptor = profile.get('paired_model')
    managed = profile.get('managed_release')
    if not (managed or descriptor):
        yield
        return
    def verify(connected=None):
        if not local_profile_available(profile, connected):
            raise ValueError('Start the installed model in Settings → Local models')

    identity = profile['id']
    with _local_switch_lock:
        if managed:
            # Only the state here: the listener is proved on the connected socket, outside this lock.
            if not local_model_service().selected(identity):
                raise ValueError('Start the installed model in Settings → Local models')
        elif model_service().get(identity).get('paired_model') != descriptor:
            raise ValueError('The paired model profile has changed')
        _local_requests[identity] = _local_requests.get(identity, 0) + 1
    try:
        yield verify if managed else None
    finally:
        with _local_switch_lock:
            if _local_requests[identity] == 1:
                del _local_requests[identity]
            else:
                _local_requests[identity] -= 1


def local_load_status():
    """The relay's per-minute counts and what runs now, for the local model dashboard."""
    from integrations import local_load
    status = model_service().status()
    activity = [sample for profile in status['profiles'] for sample in profile.get('activity', [])]
    return {**_model_relay.load.snapshot(), 'now': local_load.live_now(activity)}


def check_local_models():
    """Every connected computer is asked once for all of its models, saved here or not; nothing is written."""
    from integrations import lmstudio, local_load
    computers = remote_models.catalog_listing(remote_decks)['computers']

    def ask(profile):
        saved = model_service().get(profile['id'])
        return lmstudio.models(saved['url'], saved.get('key', ''), timeout=1.5)

    connected = [{**profile, 'status': 'online'} for profile in connected_models(computers)]
    return local_load.known_models(model_profiles(computers)['profiles'] + connected, ask)


def local_now():
    """The local model beside the limits. A failure only leaves it out: the limits and a project's page go on."""
    global _local_now
    try:
        from integrations import local_load
        with _lm_lock:
            if _local_now is None:
                _local_now = local_load.LocalNow(check_local_models, lambda: model_service().status()['profiles'])
        return _local_now.state()
    except (ImportError, OSError, ValueError) as error:
        print(f'Local model state: {type(error).__name__}', flush=True)
        return {'checked': True, 'model': None}


def model_profiles(computers=None):
    """`computers`: the connected computers' models just read, so that they are not asked again."""
    status = model_service().status()
    if any(profile.get('managed_release') for profile in status['profiles']):
        try:
            local = local_model_service().status()
        except (ImportError, OSError, ValueError):
            local = {}
        releases = {release['profile_id']: release['id'] for release in local.get('releases', [])}
        status['profiles'] = [profile for profile in status['profiles']
                              if not profile.get('managed_release') or profile['id'] in releases]
        for profile in status['profiles']:
            if profile.get('managed_release'):
                online = local['running'] and releases[profile['id']] == local['active']
                profile['status'] = 'online' if online else 'offline'
    paired = {descriptor['deck'] for profile in status['profiles'] if (descriptor := profile.get('paired_model'))}
    if computers is None:
        computers = remote_models.catalog_listing(remote_decks, paired)['computers'] if paired else []
    catalog = {row['deck']: row for row in computers}
    for profile in status['profiles']:
        if descriptor := profile.get('paired_model'):
            peer = catalog.get(descriptor['deck'], {})
            model = remote_models.catalog_match(peer.get('instance'), peer.get('models', []), descriptor)
            profile['status'] = 'online' if model else 'offline'
    return status


def published_models(available=None):
    try:
        return remote_models.active_models(model_service(), local_model_service().status(), available or local_profile_available)
    except (ImportError, OSError, ValueError):
        return [], None


def paired_profile_metadata(descriptor, model, peer_name):
    return {
        'name': f"{model['name']} · {peer_name}"[:100].strip(),
        'paired_model': descriptor,
        'models': [{
            'id': model['model'], 'name': model['name'], 'loaded': True,
            'context_length': model['context_length'], 'max_context_length': model['context_length'],
            'trained_for_tool_use': True, 'tool_tested': True,
        }],
    }


def register_paired_model(data):
    descriptor = remote_models.selection(data)
    model = remote_models.selected_model(remote_decks, descriptor)
    peer = remote_decks.get(descriptor['deck'])
    service = model_service()
    with _local_switch_lock:
        identity = service.register_paired(paired_profile_metadata(descriptor, model, peer['name']))
        return service.get(identity)


def connected_models(computers):
    for peer in computers:
        for model in peer['models']:
            descriptor = {'deck': peer['deck'], 'instance': peer['instance'],
                          'profile': model['profile'], 'model': model['model']}
            yield {'id': '', 'url': '', 'busy': model.get('busy', False), 'leases': model.get('leases', False), **paired_profile_metadata(descriptor, model, peer['name'])}


def worker_profiles():
    _, managed = published_models()
    if managed:
        yield managed
    yield from connected_models(remote_models.catalog_listing(remote_decks)['computers'])


def worker_resolve(profile):
    if descriptor := profile.get('paired_model'):
        return register_paired_model(descriptor)
    return model_service().get(profile['id'])


def action_remote_model_attach(data):
    registered = register_paired_model(data)
    status = model_profiles()
    profile = next((item for item in status['profiles'] if item['id'] == registered['id']), None)
    return {'profile': profile or model_service().public(registered), 'lmstudio': status}


def restore_local_model():
    try:
        local_model_service().restore()
    except (ImportError, OSError, ValueError) as error:
        print(f'Local model could not be restored: {type(error).__name__}', flush=True)


def saved_source(name):
    try:
        source = json.loads(opt(name, '@cc_source') or 'null')
        return source if isinstance(source, dict) or source is None else {"kind":"invalid"}
    except (ValueError, TypeError):
        return {"kind":"invalid"}


def session_source(data, agent, runtime=None):
    source = data.get('source')
    if source is None:
        if agent == 'pi':
            raise ValueError('Select a local model for Pi')
        return None
    if not isinstance(source, dict):
        raise ValueError('Invalid model source')
    kind = source.get('kind')
    if kind == 'default':
        if agent == 'pi':
            raise ValueError('Select a local model for Pi')
        return None
    if kind == 'kimi' and agent in ('claude', 'claude-kimi', 'kimi'):
        model = source.get('model', kimi_config.status()['model'])
        if model not in kimi_config.MODELS:
            raise ValueError('Unknown Kimi model')
        return {'kind':'kimi','model':model,'label':'Kimi · '+model}
    if kind == 'provider' and agent in ('claude', 'claude-provider'):
        from integrations.providers import MODEL
        provider = provider_store().get(source.get('provider'))
        model = source.get('model') or provider['model']
        if not isinstance(model, str) or not MODEL.match(model):
            raise ValueError('The model name has characters a model name cannot have')
        if not kimi_config.executable('claude-kimi'):
            raise ValueError('Install Claude Code first')
        return {'kind': 'provider', 'provider': source['provider'], 'model': model, 'label': provider['name'] + ' · ' + model}
    if kind == 'lmstudio' and agent in ('claude', 'pi'):
        service = model_service()
        profile = service.get(source.get('profile'))
        model = source.get('model')
        if not local_profile_available(profile):
            raise ValueError(remote_models.UNAVAILABLE if profile.get('paired_model') else
                             'Start the installed model in Settings → Local models')
        models = profile.get('models', [])
        if not isinstance(model, str) or not any(m['id'] == model for m in models):
            raise ValueError('Select a model from the LM Studio profile')
        if runtime == 'windows':
            if agent not in (windows_service().status().get('agents') or []):
                raise ValueError('Install the selected agent in Windows first')
        elif agent == 'pi':
            from integrations.pi import executable
            if not executable():
                raise ValueError('Install Pi first')
        elif not kimi_config.executable('claude-kimi'):
            raise ValueError('Install Claude Code first')
        binding = _model_relay.bindings.create(profile, model)
        label = profile['name']
        if not profile.get('paired_model'):
            label = ('DeckAway · ' if profile.get('managed_release') else 'LM Studio · ') + label + ' · ' + model
        return {'kind':'lmstudio','profile':profile['id'],'model':model,'binding':binding,
                'label':label}
    raise ValueError('This model source is not compatible with the selected agent')


def action_lm_save(data):
    service = model_service()
    identity = data.get('id')
    with _local_switch_lock:
        if identity:
            old = service.get(identity)
            if old.get('paired_model'):
                raise ValueError('Select the model again from its paired computer to refresh this profile')
            if old.get('managed_release'):
                raise ValueError('Manage this model in Settings → Local models')
            from integrations.lmstudio import endpoint
            if endpoint(data.get('url', '')) != old['url'] and model_profile_in_use(identity):
                raise ValueError('Close sessions using this profile before changing its address; add a separate profile instead')
        return {'profile': service.save(data)}


def action_lm_remove(data):
    identity = data.get('id')
    with _local_switch_lock:
        service = model_service()
        if service.get(identity).get('managed_release'):
            raise ValueError('Manage this model in Settings → Local models')
        if model_profile_in_use(identity):
            raise ValueError('Close sessions using this LM Studio profile before removing it')
        service.remove(identity)
    return {'lmstudio': model_profiles()}


def action_lm_check(action, data):
    service = model_service()
    profile = service.get(data.get('id'))
    if profile.get('paired_model'):
        if action != 'probe':
            raise ValueError('The paired computer owns model verification and benchmarks')
        public = service.public(profile)
        public['status'] = 'online' if local_profile_available(profile) else 'offline'
        return {'profile': public}
    if profile.get('managed_release'):
        if action != 'probe':
            raise ValueError('Manage this model in Settings → Local models')
        # The release owns its tool verification and context metadata.
        public = service.public(profile)
        public['status'] = 'online' if local_profile_available(profile) else 'offline'
        return {'profile': public}
    if action == 'probe':
        return {'profile': service.probe(profile['id'])}
    return getattr(service, action)(data)


try:
    with open(os.path.join(HERE, "VERSION")) as version_file:
        VERSION = version_file.read().strip()
except OSError:
    VERSION = "dev"
UPDATE_REPO = os.environ.get("UPDATE_REPO", "matacoder/deckaway")   # "" disables the update check
CHECKOUT = os.environ.get("CHECKOUT", "")                             # where install.sh ran from
UPDATE_STATE = os.path.expanduser("~/.config/cc-panel/update.json")
action_lock = threading.Lock()
actions_in_progress = 0
_release_lock = threading.RLock()
_auto_updates_lock = threading.RLock()
_auto_updates = None
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
STATIC = {"/icon-180.png": "image/png", "/icon-192.png": "image/png", "/icon-512.png": "image/png",
          "/manifest.webmanifest": "application/manifest+json"}


metrics_lock = threading.Lock()
metrics_cpu_sample = None
metrics_cpu_percent = None
metrics_sample_time = 0.0


def server_metrics():
    """Host CPU utilization between samples and RAM excluding reclaimable memory."""
    global metrics_cpu_sample, metrics_cpu_percent, metrics_sample_time
    result = {"cpu_percent": None, "memory_used": None, "memory_total": None}
    with metrics_lock:
        if sys.platform == "darwin":
            return mac_server_metrics(result)
        try:
            now = time.monotonic()
            if metrics_cpu_sample is None or now - metrics_sample_time >= 1:
                with open("/proc/stat") as f:
                    fields = f.readline().split()
                if fields[0] != "cpu" or len(fields) < 5:
                    raise ValueError("missing CPU counters")
                # guest/guest_nice are already included in user/nice.
                counters = [int(value) for value in fields[1:9]]
                total = sum(counters)
                idle = counters[3] + (counters[4] if len(counters) > 4 else 0)
                metrics_cpu_percent = None
                if metrics_cpu_sample is not None:
                    delta = total - metrics_cpu_sample[0]
                    idle_delta = idle - metrics_cpu_sample[1]
                    if delta > 0 and idle_delta >= 0:
                        metrics_cpu_percent = round(max(0, min(100, 100 * (delta - idle_delta) / delta)), 1)
                metrics_cpu_sample = (total, idle)
                metrics_sample_time = now
            result["cpu_percent"] = metrics_cpu_percent
        except (OSError, ValueError, IndexError):
            metrics_cpu_sample = None
            metrics_cpu_percent = None
        try:
            with open("/proc/meminfo") as f:
                memory = {parts[0].rstrip(":"): int(parts[1]) * 1024
                          for line in f if len(parts := line.split()) >= 2}
            total = memory["MemTotal"]
            available = memory["MemAvailable"]
            if total > 0:
                result.update(memory_total=total, memory_used=max(0, min(total, total - available)))
        except (OSError, ValueError, KeyError):
            pass
    return result


def mac_server_metrics(result):
    """Use cumulative counters: HTTP handlers run on different threads."""
    global metrics_cpu_sample, metrics_cpu_percent, metrics_sample_time
    try:
        import psutil
        now = time.monotonic()
        if metrics_cpu_sample is None or now - metrics_sample_time >= 1:
            cpu = psutil.cpu_times()
            total, idle = sum(cpu), cpu.idle
            metrics_cpu_percent = None
            if metrics_cpu_sample is not None:
                delta, idle_delta = total - metrics_cpu_sample[0], idle - metrics_cpu_sample[1]
                if delta > 0 and idle_delta >= 0:
                    metrics_cpu_percent = round(max(0, min(100, 100 * (delta - idle_delta) / delta)), 1)
            metrics_cpu_sample = (total, idle)
            metrics_sample_time = now
        memory = psutil.virtual_memory()
        result.update(cpu_percent=metrics_cpu_percent, memory_total=memory.total,
                      memory_used=max(0, min(memory.total, memory.total - memory.available)))
    except ImportError:
        return macos_metrics.add(result)
    except OSError:
        pass
    return result


def _cookie_key():
    """Per-install secret mixed with the password: changing the password logs everyone out."""
    path = os.path.expanduser("~/.config/cc-panel/secret")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, os.urandom(32))
        os.close(fd)
    with open(path, "rb") as f:
        return hashlib.sha256(f.read() + PANEL_PASSWORD.encode()).digest()


COOKIE_KEY = _cookie_key()
sign_outs = SignOuts(os.path.expanduser("~/.config/cc-panel/sign-outs.json"))
failed_logins = {}  # ip -> (count, last_ts), reservations include in-flight attempts
login_lock = threading.Lock()
input_locks = {}
input_locks_lock = threading.Lock()


def reserve_login(ip):
    """One attempt counted before the request body is read (it may arrive slowly): 5 a minute per address,
    100 a minute in all. False when the limit is reached."""
    with login_lock:
        now = time.time()
        for old_ip, (_, timestamp) in list(failed_logins.items()):
            if now - timestamp >= 60:
                failed_logins.pop(old_ip, None)
        count, _ = failed_logins.get(ip, (0, 0))
        if count >= 5 or sum(value[0] for value in failed_logins.values()) >= 100:
            return False
        failed_logins[ip] = (count + 1, now)
        return True


def release_login(ip):
    """A successful attempt gives its place back; reservations of concurrent requests stay."""
    with login_lock:
        count, last = failed_logins.get(ip, (1, time.time()))
        if count <= 1:
            failed_logins.pop(ip, None)
        else:
            failed_logins[ip] = (count - 1, last)


last_expiry = [0]


def make_token():
    # Each sign-in gets its own expiry second, so that logging out ends only that one cookie.
    with login_lock:
        last_expiry[0] = max(int(time.time()) + COOKIE_DAYS * 86400, last_expiry[0] + 1)
        exp = str(last_expiry[0])
    sig = hmac.new(COOKIE_KEY, exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def token_valid(token):
    exp, _, sig = (token or "").partition(".")
    # Cookie bytes arrive as latin-1; compare_digest refuses non-ASCII text with a TypeError (a 500).
    if not exp.isdigit() or len(exp) > 12 or int(exp) < time.time() or not re.fullmatch(r"[0-9a-f]{64}", sig):
        return False
    return (hmac.compare_digest(sig, hmac.new(COOKIE_KEY, exp.encode(), hashlib.sha256).hexdigest())
            and not sign_outs.ended_token(token))


def end_sign_in(token):
    """Logging out ends this cookie everywhere it was copied; other devices stay signed in."""
    if token_valid(token):
        sign_outs.end(token, int(token.partition(".")[0]))

# Isolated remote terminals (Settings -> Network): a connected computer's ttyd page is served under a
# signed capability path with `CSP: sandbox`, so its scripts run in an opaque origin and cannot reach
# the gateway's API, cookies or other computers. Its token and WebSocket requests carry no cookie
# (opaque origin), so the path itself is the credential: bound to one computer, valid for 12 hours.
CAPABILITY_TTL = 2 * 3600  # Every terminal opening mints a new one; a leaked link soon stops working.
CAPABILITY_IN_LOG = re.compile(r'/c/[^/\s]+/')
ISOLATED_ROUTE = re.compile(r'^/deck/([0-9a-f]{24})/c/([0-9a-f]{1,12}\.[0-9a-f]{64})(/t(?:/.*)?)$')
SANDBOX = "sandbox allow-scripts allow-forms allow-popups allow-modals allow-downloads; frame-ancestors 'self'"
# The parent cannot style an opaque terminal. Its own stylesheet uses the browser's dark palette.
ISOLATED_TERMINAL_STYLE = b"""<style>
:root,.xterm .xterm-viewport{color-scheme:dark}
@media not (forced-colors:active){
  .xterm .xterm-viewport{scrollbar-color:GrayText Canvas}
  .xterm .xterm-viewport::-webkit-scrollbar,.xterm .xterm-viewport::-webkit-scrollbar-track{background-color:Canvas}
  .xterm .xterm-viewport::-webkit-scrollbar-thumb{background-color:GrayText}
}
</style>"""


TERMINAL_EPOCH = os.path.expanduser("~/.config/cc-panel/terminal-epoch")


def hide_capabilities(text):
    text = pages.IN_LOG.sub('/h/***', text)
    return near.IN_LOG.sub('/n/***/', CAPABILITY_IN_LOG.sub('/c/***/', text))


def terminal_epoch():
    try:
        with open(TERMINAL_EPOCH) as stream:
            return int(stream.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def revoke_terminal_links():
    """Logging out ends every isolated terminal link issued so far, without waiting for them to expire."""
    from pathlib import Path
    from integrations.relay import private_write
    private_write(Path(TERMINAL_EPOCH), terminal_epoch() + 1)


def page_link(deck, place):
    """The signed address of an HTML file (`integrations/pages.py`), bound to its computer and folder."""
    site = pages.pack(place["site"])
    return f"/h/{deck or 'here'}/{terminal_capability(f'page:{deck}:{site}')}/{site}{pages.url_path(place['path'])}"


def _capability_signature(identity, expiry):
    message = f"deck-terminal:{identity}:{expiry}:{terminal_epoch()}"
    return hmac.new(COOKIE_KEY, message.encode(), hashlib.sha256).hexdigest()


def terminal_capability(identity, now=None):
    expiry = format(int((now or time.time()) + CAPABILITY_TTL), "x")
    return expiry + "." + _capability_signature(identity, expiry)


def capability_valid(identity, token, now=None):
    expiry, _, sig = token.partition(".")
    if int(expiry, 16) < (now or time.time()):
        return False
    return hmac.compare_digest(sig, _capability_signature(identity, expiry))

os.makedirs(project_directory.get(), exist_ok=True)


def tmux(*args, check=True):
    r = subprocess.run([*TMUX_COMMAND, *args], capture_output=True, encoding="utf-8", errors="replace", timeout=10, input="", **TMUX_PROCESS)
    if check and r.returncode:
        raise RuntimeError(r.stderr.strip() or f"tmux {args[0]} failed")
    return r.stdout


def session_exists(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return False
    return subprocess.run([*TMUX_COMMAND, "has-session", "-t", f"={PREFIX}{name}:"], capture_output=True, timeout=10, input=b"", **TMUX_PROCESS).returncode == 0


def opt(name, key):
    out = tmux("show-options", "-t", f"={PREFIX}{name}:", "-qv", key, check=False).strip()
    return out or None


def join_rows(runtime):
    """`capture-pane -J` joins the rows a long line wrapped into. ConPTY (an agent in Windows) clears every row by
    writing spaces up to its end, so tmux takes each full row as wrapped and -J glued unrelated lines with a row of
    spaces between them, wider than any phone."""
    return () if NATIVE_WINDOWS or runtime == "windows" else ("-J",)


WINDOWS_PROJECT_RE = re.compile(r'^/mnt/[a-z]/(?:Users/[^/]+/(?:(?:dev|projects)/)?|(?:dev|projects)/)([^/]+)', re.I)


def session_group(path):
    roots = {project_directory.get(), os.path.expanduser('~/projects'), os.path.expanduser('~/dev')}
    win_home = windows_service().home()
    if win_home:
        roots.update({os.path.join(win_home, 'dev'), os.path.join(win_home, 'projects'), win_home})
    saved = project_directory.get_windows()
    if saved:
        from integrations.windows import to_linux
        try:
            roots.add(to_linux(saved))
        except ValueError:
            pass
    for root in sorted(roots, key=len, reverse=True):
        root = root.rstrip(os.sep)
        if path.startswith(root + os.sep):
            return os.path.relpath(path, root).split(os.sep)[0].removesuffix('.worktrees')
    match = WINDOWS_PROJECT_RE.match(path)
    if match:
        return match.group(1).removesuffix('.worktrees')
    return 'другое'


def list_sessions(preview_name=None, preview_revision=None, question_metadata=False):
    fmt = ("#{session_name}\t#{session_created}\t#{session_attached}\t#{pane_current_path}\t"
           "#{pane_current_command}\t#{window_activity}\t#{@cc_agent}\t#{@cc_sid}\t#{@cc_skip}\t#{@cc_source}\t#{@cc_title}"
           "\t#{@cc_containers}\t#{@cc_docker}\t#{@cc_auto_title}\t#{@cc_runtime}\t#{pane_id}:#{pane_pid}:#{@cc_sid}\t#{@cc_quiet}"
           "\t#{window_width}x#{window_height}\t#{@cc_slept}")
    out = tmux("list-sessions", "-F", fmt, check=False)
    result = []
    named = network_settings.get().get('auto_titles') is not False
    waiting = decision_counts() if out.strip() else {}
    for line in out.splitlines():
        sname, created, attached, path, cmd, activity, agent, sid, skip, source, title, containers, docker, auto, runtime, instance, quiet, size, slept = (line.split("\t") + [""] * 19)[:19]
        if not sname.startswith(PREFIX):
            continue
        name = sname[len(PREFIX):]
        # The name its owner gave outranks the one a model keeps up to date.
        title = owner_title(name, title) or (auto if named else "")
        group = session_group(path)
        agent = agent or "claude"
        screen = lambda target=f"={sname}:": tmux("capture-pane", "-p", "-t", target, check=False)
        now = time.time()
        if NATIVE_WINDOWS:
            activity = session_activity().observed((name, created), size, int(created or 0), now, screen)
        else:
            activity = session_activity().shown((name, created), size, int(activity or 0), now,
                                                screen=screen if cli_agents.noisy_activity(agent) else None)
        item = {
            "name": name, "title": title or name, "created": int(created or 0), "attached": int(attached or 0),
            "activity": activity, "group": group, "agent": agent,
            "path": path, "running": is_running(agent, cmd, runtime), "command": cmd,
            "sid": sid or None, "skip": skip == "1",
            "docker": docker,  # Where the running agent's containers really go: "local", a computer's id, "" = started before this was kept.
            "containers": containers,  # "" = this computer's default, "local", or the id of the computer chosen for this session.
            "runtime": runtime,  # "windows": the agent runs in Windows itself, started from WSL; "" = here.
        }
        if waiting.get((name, item["created"])):
            item["decisions"] = waiting[(name, item["created"])]  # Waiting for the owner's answer (`decisions_payload`).
        if _spend and (spent := _spend.of(name, item["created"])):
            item["spend"] = spent  # Tokens of its conversations today (`integrations/spend.py`), as of the last minute.
        if quiet.isdigit():
            item["quiet"] = int(quiet)  # When its owner said the waiting work needs no reply (`action_quiet`).
        if slept.isdigit() and not item["running"]:
            item["slept"] = int(slept)  # When upkeep stopped the idle agent (`sleep_session`); waking continues it.
        try:
            model_source = json.loads(source or 'null')
            if isinstance(model_source, dict):
                item['source'] = {k:v for k,v in model_source.items() if k in ('kind','profile','provider','model','binding','label')}
        except ValueError:
            pass
        if question_metadata:
            item["instance"] = instance
        if name == preview_name:
            if model := session_model(agent, sid):
                item["model"] = model
            preview_ansi = tmux("capture-pane", "-p", "-e", *join_rows(runtime), "-t", f"={sname}:", "-S", "-2000", check=False)
            # Only the coloured copy: every page since 0.1.0 reads it first, and a plain one doubled each answer.
            revision = hashlib.sha256(preview_ansi.encode()).hexdigest()
            item["preview_revision"] = revision
            if revision != preview_revision:
                item["preview_ansi"] = preview_ansi
        result.append(item)
    session_activity().forget({(s["name"], str(s["created"])) for s in result})
    return sorted(result, key=lambda s: (s["group"], s["name"]))


_activity = None


def session_activity():
    global _activity
    from integrations.activity import Activity
    with _gallery_lock:
        if _activity is None:
            _activity = Activity()
        return _activity


AGENTS = {
    # name: (label, process names as seen in pane_current_command, skip-permissions flag)
    "claude": ("Claude", {"claude"}, " --dangerously-skip-permissions"),
    "codex": ("Codex", {"codex", "codex-x86_64-un", "codex-aarch64-u"}, " --dangerously-bypass-approvals-and-sandbox"),
    "claude-kimi": ("Claude · Kimi", {"claude"}, " --dangerously-skip-permissions"),
    "claude-provider": ("Claude", {"claude"}, " --dangerously-skip-permissions"),  # on a saved provider's model
    "kimi": ("Kimi Code", {"kimi", "kimi-code"}, " --auto"),
    "pi": ("Pi", {"pi", "node"}, ""),
    "shell": ("Терминал", set(), ""),
}
SHELLS = {"bash", "zsh", "sh", "fish", "dash"}
WINDOWS_SHELLS = {"powershell", "pwsh", "cmd"}
# "init": how some WSL builds name a process started through interop.
WINDOWS_PROGRAMS = {"powershell.exe", "claude.exe", "codex.exe", "agy.exe", "antigravity.exe", "init"}
# Claude Code itself, whatever serves its model: one conversation format, one way to start and continue.
CLAUDE_FAMILY = ("claude", "claude-kimi", "claude-provider")
SOURCE_KINDS = ('kimi', 'lmstudio', 'provider')  # Where a session's model comes from when not the agent's own.
INSTALLERS = {
    "claude": "curl -fsSL https://claude.ai/install.sh | bash",
    "codex": "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh",
}
INSTALLERS["kimi"] = "curl -fsSL https://code.kimi.com/kimi-code/install.sh | bash"
INSTALLERS["pi"] = 'npm install --global --engine-strict --prefix "$HOME/.local" @earendil-works/pi-coding-agent@1.0.2 --no-audit --no-fund'
LOGINS = {
    "claude": "claude",  # first start asks to log in; afterwards /login switches accounts
    "codex": "codex login --device-auth",
}
# Agents that are only a program in a terminal are described once, in integrations/agents.py.
for _agent, _spec in cli_agents.CLI.items():
    AGENTS[_agent] = (_spec['label'], set(_spec['processes']), _spec['skip'])
    INSTALLERS[_agent] = _spec['install']
    LOGINS[_agent] = _spec['login']


VERSION_NAME = re.compile(r'\d+\.\d+\.\d+[\w.+-]{0,24}')


def is_running(agent, cmd, runtime=''):
    if NATIVE_WINDOWS:
        cmd = os.path.basename(cmd).lower().removesuffix(".exe")
        if agent == "shell":
            return cmd not in WINDOWS_SHELLS
        return agent != "" and (cmd in AGENTS.get(agent, AGENTS["shell"])[1] or
                (agent in CLAUDE_FAMILY and (cmd == "node" or VERSION_NAME.fullmatch(cmd) is not None)))
    if runtime == 'windows':
        # Through WSL the pane shows the Windows program started in it: PowerShell, the agent inside it.
        return agent != 'shell' and cmd in WINDOWS_PROGRAMS
    if agent == "shell":
        return cmd not in SHELLS
    # Claude Code's own installer runs the binary from a file named after its version (versions/2.1.296),
    # and macOS reports that file name instead of "claude".
    # An agent this version does not know (a session left by a newer one) reads as a plain terminal.
    names = AGENTS.get(agent, AGENTS["shell"])[1]
    return cmd in names or ('claude' in names and VERSION_NAME.fullmatch(cmd) is not None)


class ModelNotReady(ValueError):
    """A managed model session can resume after its runtime becomes ready."""


def bound_model_profile(source, *, resume=False):
    service = model_service()
    binding = _model_relay.bindings.get(source.get('binding'))
    profile = service.get(binding['profile'])
    if (binding['profile'] != source.get('profile') or binding['model'] != source.get('model')
            or binding['url'] != profile['url'] or binding.get('paired_model') != profile.get('paired_model')):
        raise ValueError('Saved model binding differs from its profile')
    if resume and profile.get('managed_release'):
        # On Windows a process can own a listening port before it is answering model requests.
        # Read the job before an availability probe, which can itself be slow during startup.
        try:
            status = local_model_service().status()
        except (ImportError, OSError, ValueError):
            status = {}
        job = status.get('job') or {}
        if not status.get('running') or (job.get('state') == 'running' and job.get('action') in ('start', 'restore')):
            raise ModelNotReady('Start the installed model in Settings → Local models')
    if not local_profile_available(profile):
        raise ModelNotReady(remote_models.UNAVAILABLE if profile.get('paired_model') else
                            'Start the installed model in Settings → Local models')
    if _model_relay.server is None:
        raise ValueError('Local model relay is unavailable; restart the panel')
    return profile


def windows_agent_cmd(agent, path, sid, resume, skip, source=None):
    windows = windows_service()
    if source is None:
        return windows.command(agent, path, sid, resume, skip)
    if not isinstance(source, dict) or source.get('kind') != 'lmstudio' or agent not in ('claude', 'pi'):
        raise ValueError('This model source is not compatible with the selected Windows agent')
    from integrations.windows_harness import command
    profile = bound_model_profile(source, resume=resume)
    model = next((item for item in profile.get('models', []) if item['id'] == source['model']), None)
    if model is None:
        raise ValueError('Saved local model is unavailable')
    context = model.get('context_length') or model.get('max_context_length')
    search = local_search_service().selected_url() if NATIVE_WINDOWS else ''
    return command(windows, _model_relay.directory, agent, path, sid, resume, skip, source['binding'],
                   source['model'], context, search=search)


def agent_cmd(agent, sid=None, resume=False, skip=False, name=None, source=None):
    """Shell command that starts (or resumes) the agent in a pane; None for a plain terminal."""
    if agent == "shell":
        return None
    if source is not None:
        if not isinstance(source, dict) or source.get('kind') not in SOURCE_KINDS:
            raise ValueError('Invalid saved model source')
        if (source['kind'] == 'provider') != (agent == 'claude-provider'):
            raise ValueError('Saved provider source is incompatible with this agent')
        if source['kind'] == 'lmstudio' and agent not in ('claude', 'pi'):
            raise ValueError('Saved local source is incompatible with this agent')
        if source['kind'] == 'kimi' and (agent not in ('kimi','claude-kimi') or source.get('model') not in kimi_config.MODELS):
            raise ValueError('Invalid saved Kimi source')
    flag = AGENTS[agent][2] if skip else ""
    launcher = ""
    if source and source.get('kind') == 'lmstudio':
        bound_model_profile(source, resume=resume)
        launcher = shlex.join([sys.executable, os.path.join(HERE, 'session_hook.py'), 'pi-local' if agent == 'pi' else 'claude-local', source['binding']])
        if search := local_search_service().selected_url():
            launcher += ' --deck-search ' + shlex.quote(search)
    elif agent == "claude-provider":
        from integrations.providers import IDENTITY, MODEL
        if not IDENTITY.match(str(source.get('provider'))) or not MODEL.match(str(source.get('model'))):
            raise ValueError('Invalid saved provider source')
        provider_store().get(source['provider'])
        launcher = shlex.join([sys.executable, os.path.join(HERE, 'session_hook.py'), 'claude-provider', source['provider'], source['model']])
    elif agent in ("kimi", "claude-kimi"):
        if not kimi_config.status()["configured"]:
            raise ValueError("Сначала сохраните ключ Kimi в настройках панели")
        if not kimi_config.executable(agent):
            raise ValueError("Сначала установите " + ("Claude" if agent == "claude-kimi" else "Kimi Code"))
        launcher = shlex.join([sys.executable, os.path.join(HERE, "session_hook.py"), agent])
        if source and source.get('kind') == 'kimi':
            launcher += ' --deck-model '+shlex.quote(source['model'])
    if agent == "pi":
        if not source or source.get('kind') != 'lmstudio' or not valid_sid(sid):
            raise ValueError('Pi requires a saved local model and conversation ID')
        return launcher + ' --session-id ' + shlex.quote(sid) + (' --deck-resume' if resume else '') + (' --name '+shlex.quote(name) if name else '')
    if agent in cli_agents.CLI:
        return cli_agents.command(agent, sid, resume, skip)
    if agent == "kimi":
        if resume and not (isinstance(sid, str) and sid.startswith("session_") and valid_sid(sid[8:])):
            raise ValueError("ID разговора Kimi не сохранён. Выберите разговор вручную в терминале.")
        return launcher + (" --session " + shlex.quote(sid) if resume else "") + flag
    if agent == "codex":
        if resume and not valid_sid(sid):
            raise ValueError("ID разговора Codex не сохранён. Возобновите нужный разговор через codex resume; автоматический выбор последнего отключён.")
        return f"codex --no-daemon --no-alt-screen resume {shlex.quote(sid)}{flag}" if resume else f"codex --no-daemon --no-alt-screen{flag}"
    # The classic renderer: the fullscreen one Claude Code offers (and starts with on some computers) draws on
    # the alternate screen, where tmux keeps no scrollback and the page has nothing to show above it.
    claude = CLASSIC + (launcher or "claude")
    if resume:
        if transcript_exists(sid):
            return claude + f" --resume {sid}{flag}"
        raise ValueError("Транскрипт этого разговора Claude не найден. Выберите разговор вручную или запустите новый.")
    return claude + f" --session-id {sid}{flag}" + (f" -n {name}" if name else "")


CLASSIC = "CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 "


def containers_choice(raw):
    """What a request says about a session's containers -> None (the default), 'local' or a marked computer's id."""
    if raw is None:
        return None
    if raw in ('', 'local'):
        return 'local'
    if not isinstance(raw, str) or not containers_service().available(raw):
        raise ValueError('Этот компьютер не отмечен для контейнеров')
    return raw


def action_session_containers(d):
    name = d.get('name', '')
    if not session_exists(name):
        raise ValueError('нет такой сессии')
    if (opt(name, '@cc_agent') or 'claude') == 'shell':
        raise ValueError('В терминале компьютер для контейнеров выбирается вручную: docker --context')
    choice = containers_choice(d.get('containers', ''))
    tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_containers', choice)
    return {'containers': choice}


def with_containers(command, choice=None):
    """Docker commands of an agent started now go to the computer chosen for this session, or to the default one.

    Set on the command itself: a shell profile that exports DOCKER_HOST would win over the session's environment."""
    if not command:
        return command
    try:
        extra = containers_service().environment(choice)
    except OSError:
        raise ValueError('Docker settings could not be read; check the selected computer and retry') from None
    return ''.join(f'{key}={shlex.quote(value)} ' for key, value in extra.items()) + command


def note_containers(name, choice=None):
    """Kept on the session: the Docker its agent was really started with. The default may change later, and a
    running agent keeps what it got."""
    try:
        machine = containers_service().target(choice)
    except (OSError, ValueError):
        machine = None
    tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_docker', machine['id'] if machine else 'local', check=False)


def type_line(name, text):
    paste_to_tmux(name, text, bracketed=False)
    tmux("send-keys", "-t", f"={PREFIX}{name}:", "Enter")


def process_exists(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def stop_children(name):
    """Terminate whatever runs in the pane's shell (normally claude)."""
    if NATIVE_WINDOWS:
        # psmux verifies the pane's original process identity before ending its owned process tree.
        from integrations.windows_native import powershell_argv
        tmux("respawn-pane", "-k", "-t", f"={PREFIX}{name}:", "-c", session_folder(name), "--", *powershell_argv())
        return
    shell = int(tmux("display-message", "-p", "-t", f"={PREFIX}{name}:", "#{pane_pid}").strip())
    kids = subprocess.run(["pgrep", "-P", str(shell)], capture_output=True, text=True, timeout=10, input="").stdout.split()
    pids = [int(p) for p in kids]
    for sig, wait in ((signal.SIGTERM, 8), (signal.SIGKILL, 2)):
        for p in pids:
            try:
                os.kill(p, sig)
            except ProcessLookupError:
                pass
        deadline = time.time() + wait
        while time.time() < deadline and any(process_exists(p) for p in pids):
            time.sleep(0.2)
        if not any(process_exists(p) for p in pids):
            return


def add_worktree(repo, project, name, branch):
    """git worktree in ~/projects/<project>.worktrees/<name>, branch created if missing."""
    if not BRANCH_RE.match(branch) or ".." in branch:
        raise ValueError("неверное имя ветки")
    if not os.path.exists(os.path.join(repo, ".git")):
        raise ValueError(f"{project} не git-репозиторий: укажите Git URL или сделайте git init")
    wt = os.path.join(project_directory.get(), f"{project}.worktrees", name)
    if os.path.exists(wt):
        return wt
    exists = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
                            capture_output=True, timeout=30, input=b"").returncode == 0
    args = ["git", "-C", repo, "worktree", "add", wt] + ([branch] if exists else ["-b", branch])
    r = subprocess.run(args, capture_output=True, text=True, timeout=120, input="")
    if r.returncode:
        raise ValueError("git worktree: " + r.stderr.strip()[-500:])
    return wt


def resolve_path(d, name):
    """Either any folder outside ~/.config/cc-panel ("path") or <projects>/<project> (+clone, +worktree)."""
    from pathlib import Path
    from integrations.files import _blocked
    home = Path(os.path.realpath(os.path.expanduser("~")))
    if d.get("path"):
        raw = d["path"]
        if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
            raise ValueError("неверный путь проекта")
        raw = normalize_fs_path(raw.strip())
        if NATIVE_WINDOWS:
            from integrations.files import _resolve
            raw = str(_resolve(str(home), raw)[1])
        expanded = str(home) if raw == "~" else str(home / raw[2:]) if raw.startswith("~/") else os.path.expanduser(raw)
        if not os.path.isabs(expanded):
            raise ValueError("укажите полный путь к папке (начинающийся с / или ~)")
        path = os.path.realpath(expanded)
        if _blocked(Path(path), home):
            raise ValueError("Эта папка хранит настройки и ключи панели и недоступна здесь")
        if os.path.exists(path):
            if not os.path.isdir(path):
                raise ValueError("Это не папка")
        elif d.get("create"):
            try:
                os.makedirs(path, exist_ok=True)
            except PermissionError:
                raise ValueError("Нет прав на создание этой папки") from None
            except OSError:
                raise ValueError("Не удалось создать папку") from None
        else:
            raise ValueError("Папка не найдена")
        return path
    project = d.get("project") or name
    if not isinstance(project, str) or not PROJ_RE.fullmatch(project) or ".." in project or project.endswith(".worktrees"):
        raise ValueError("неверное имя проекта")
    path = os.path.join(project_directory.get(), project)
    clone_into(d.get("git"), path)
    os.makedirs(path, exist_ok=True)
    if d.get("worktree"):
        path = add_worktree(path, project, name, (d.get("branch") or name).strip())
    return path


def clone_into(git, path):
    """A repository picked in the new-session form is cloned into its folder unless that folder is already there."""
    git = (git or "").strip() if isinstance(git, str) else ""
    if not git or os.path.exists(path):
        return
    if not GIT_RE.match(git):
        raise ValueError("неверный git URL")
    r = subprocess.run(["git", "clone", "--", git, path], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, input="")
    if r.returncode:
        raise ValueError("git clone: " + r.stderr.strip()[-500:])


def create_session(name, path, agent, skip, sid=None, command=None, source=None):
    pane = []
    if NATIVE_WINDOWS:
        from integrations.windows_native import powershell_argv
        pane = ["--", *powershell_argv(command)]
    tmux("new-session", "-d", "-s", f"{PREFIX}{name}", "-c", path, "-x", "200", "-y", "50", *pane)
    if NATIVE_WINDOWS:
        tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_runtime", "windows")
    tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_agent", agent)
    tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_skip", "1" if skip else "0")
    if sid:
        tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_sid", sid)
    if source:
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_source', json.dumps(source, separators=(',',':')))
    if command and not NATIVE_WINDOWS:
        time.sleep(0.5)
        type_line(name, command)


session_creation_lock = threading.Lock()
creating_names = set()  # Names taken by sessions still being made, under session_creation_lock.


def action_new(d):
    name, agent = d.get("name", ""), d.get("agent") or "claude"
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError("имя сессии: латиница, цифры, - и _, до 32 символов")
    if agent not in AGENTS:
        raise ValueError("неизвестный агент")
    # The name is reserved under the lock, the rest runs outside it: a clone can take minutes, and other
    # new sessions and renames must not wait for it.
    with session_creation_lock:
        name = unique_name(name, lambda value: value in creating_names or session_exists(value), 32)
        creating_names.add(name)
    try:
        return _action_new(d, name, agent)
    finally:
        with session_creation_lock:
            creating_names.discard(name)


def _action_new(d, name, agent):
    if NATIVE_WINDOWS or d.get('runtime') == 'windows':
        return new_windows_session(d, name, agent)
    local_leader_skill(agent)
    path = resolve_path(d, name)
    skip = bool(d.get("skip")) and agent not in ("shell", "pi")
    sid = str(uuid.uuid4()) if agent in (*CLAUDE_FAMILY, "pi") or cli_agents.keeps_id(agent) else None
    choice = containers_choice(d.get('containers')) if agent != 'shell' else None
    selected = d.get('source')
    guard = _local_switch_lock if isinstance(selected, dict) and selected.get('kind') == 'lmstudio' else nullcontext()
    with guard:
        source = session_source(d, agent)
        if source and source.get('kind') == 'kimi' and agent == 'claude':
            agent = 'claude-kimi'
        if source and source.get('kind') == 'provider':
            agent = 'claude-provider'
        if source is None:
            create_session(name, path, agent, skip, sid, with_containers(agent_cmd(agent, sid, False, skip, name), choice))
        else:
            try:
                create_session(name, path, agent, skip, sid, with_containers(agent_cmd(agent, sid, False, skip, name, source), choice), source)
            except Exception:
                if source.get('binding'):
                    _model_relay.bindings.remove(source['binding'])
                raise
    if choice:
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_containers', choice)
    if agent != 'shell':  # A terminal has no agent command to carry the choice.
        note_containers(name, choice)
    return {"name": name}


def new_windows_session(d, name, agent, sid=None):
    """Start a Windows agent with its own conversation and, if selected, an exact local model."""
    from integrations.windows import AGENTS as WINDOWS_AGENTS
    selected = d.get('source')
    if agent not in WINDOWS_AGENTS or (selected is not None and
            (not isinstance(selected, dict) or selected.get('kind') not in ('default', 'lmstudio'))):
        raise ValueError('This model source is not compatible with the selected Windows agent')
    local_leader_skill(agent, 'windows')
    service = windows_service()
    if NATIVE_WINDOWS and not d.get('windows_path'):
        path = resolve_path(d, name)
    else:
        # WSL's git clones into the Windows folder (/mnt/<drive>/...) before it is made empty.
        clone_into(d.get('git'), service.folder(d.get('windows_path'), create=False))
        path = service.folder(d.get('windows_path'))
    skip = bool(d.get('skip')) and agent not in ('shell', 'pi')
    sid = sid or (str(uuid.uuid4()) if agent in ('claude', 'pi') else None)
    guard = _local_switch_lock if selected and selected.get('kind') == 'lmstudio' else nullcontext()
    with guard:
        source = session_source(d, agent, runtime='windows')
        if source is None:
            create_session(name, path, agent, skip, sid, windows_agent_cmd(agent, path, sid, False, skip))
        else:
            try:
                create_session(name, path, agent, skip, sid, windows_agent_cmd(agent, path, sid, False, skip, source), source)
            except Exception:
                _model_relay.bindings.remove(source['binding'])
                raise
        if not NATIVE_WINDOWS:
            tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_runtime', 'windows')
    return {'name': name}


# The first message of a session moved to the other side: the conversation itself stays where it was.
HANDOFF = ("Context from session {old}, which ran {before}. Its conversation is not carried over; its summary:\n\n"
           "{summary}\n\nYou now run {after}, in {folder}. Take this as context and wait for my next message.")
WHERE = {'windows': 'in Windows (PowerShell)', 'wsl': 'in Linux (WSL)'}


def action_session_move(d):
    """The same work in a new session on the other side: Windows itself or WSL. Agents cannot carry a
    conversation between the two, so the new one gets the old one's summary; the old session is left as is."""
    if NATIVE_WINDOWS:
        raise ValueError('This DeckAway installation runs Windows sessions')
    from integrations.windows import AGENTS as WINDOWS_AGENTS
    name, runtime = d.get('name', ''), d.get('runtime')
    if not session_exists(name) or runtime not in WHERE:
        raise ValueError('нет такой сессии')
    agent, before = opt(name, '@cc_agent') or 'claude', 'windows' if opt(name, '@cc_runtime') == 'windows' else 'wsl'
    if agent not in WINDOWS_AGENTS or agent == 'pi' or before == runtime or (saved_source(name) or {}).get('kind') == 'lmstudio':
        raise ValueError('Эту сессию нельзя перенести')
    folder = tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{pane_current_path}').strip()
    with session_creation_lock:
        new = unique_name(name[:28] + ('-win' if runtime == 'windows' else '-wsl'),
                          lambda value: value in creating_names or session_exists(value), 32)
        creating_names.add(new)
    try:
        if runtime == 'windows':
            new_windows_session({'windows_path': d.get('windows_path'), 'skip': opt(name, '@cc_skip') == '1'}, new, agent)
        else:
            if not os.path.isdir(folder):
                raise ValueError('Папки этой сессии больше нет')
            sid = str(uuid.uuid4()) if agent == 'claude' else None
            create_session(new, folder, agent, opt(name, '@cc_skip') == '1', sid, agent_cmd(agent, sid, False, opt(name, '@cc_skip') == '1', new))
    finally:
        with session_creation_lock:
            creating_names.discard(new)
    summary = (session_info(name, DEFAULT_LANGUAGE).get('summary') or {}).get('text') if agent != 'shell' else ''
    if summary:
        where = windows_service_folder(new) if runtime == 'windows' else folder
        schedule_service().add(new, HANDOFF.format(old=name, before=WHERE[before], summary=summary, after=WHERE[runtime], folder=where), 'idle')
    return {'name': new, 'summary': bool(summary)}


_windows_looks, _windows_looks_lock = {}, threading.Lock()


def windows_codex_sid(name, agent, sid):
    """Codex in Windows runs no DeckAway hook: its conversation id is read from the file it writes, in the
    session's folder since the session (or its last restart with a new conversation) began."""
    if sid or agent != 'codex' or opt(name, '@cc_runtime') != 'windows':
        return sid
    with _windows_looks_lock:
        if time.monotonic() - _windows_looks.get(name, -60) < 15:
            return sid
        _windows_looks[name] = time.monotonic()
    from integrations.windows import codex_conversation, codex_shared_folder
    folder = windows_service_folder(name)
    fmt = '#{session_name}\t#{@cc_agent}\t#{@cc_runtime}\t#{pane_current_path}'
    if codex_shared_folder(tmux('list-sessions', '-F', fmt, check=False), PREFIX + name, folder):
        return sid
    since = opt(name, '@cc_since') or tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{session_created}').strip()
    try:
        found = codex_conversation(windows_service().home(), folder, float(since or 0) - 5)
    except (OSError, ValueError):
        return sid
    if found:
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_sid', found)
    return found or sid


def windows_service_folder(name):
    from integrations.windows import to_windows
    return to_windows(tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{pane_current_path}').strip()) or ''


def action_rename(d):
    name, title = d.get('name', ''), d.get('title', '')
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or not session_exists(name):
        raise ValueError('Session not found')
    if not isinstance(title, str) or not title.strip() or len(title) > 100 or not title.isprintable():
        raise ValueError('Invalid session title')
    with session_creation_lock:
        used = {(s.get('title') or s['name']).casefold() for s in list_sessions() if s['name'] != name} | {n.casefold() for n in creating_names}
        title = unique_name(title.strip(), lambda value: value.casefold() in used, 100)
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_title', title)
    return {'name': name, 'title': title}


def action_quiet(d):
    """The owner saw what the session waits with and needs not answer: every page drops its "finished" mark,
    and a summary written before this moment stops asking."""
    name = d.get('name', '')
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or not session_exists(name):
        raise ValueError('Session not found')
    at = int(time.time())
    tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_quiet', str(at))
    return {'name': name, 'quiet': at}


def action_restart(d):
    name = d.get("name", "")
    if not session_exists(name):
        raise ValueError("нет такой сессии")
    skip, agent = opt(name, "@cc_skip") == "1", opt(name, "@cc_agent") or "claude"
    sid = opt(name, "@cc_sid")
    new = d.get("mode") == "new"
    if new and (agent in (*CLAUDE_FAMILY, "pi") or cli_agents.keeps_id(agent)):
        sid = str(uuid.uuid4())
    elif new and agent in ("codex", "kimi"):
        sid = None
    source = saved_source(name)
    target = f"={PREFIX}{name}:"
    windows = opt(name, '@cc_runtime') == 'windows'
    if windows and not new:
        sid = windows_codex_sid(name, agent, sid)
    if not windows:
        cmd = with_containers(agent_cmd(agent, sid, not new, skip, name, source), opt(name, '@cc_containers'))
    path = tmux("display-message", "-p", "-t", target, "#{pane_current_path}").strip()
    if windows:
        cmd = windows_agent_cmd(agent, path, sid, not new and agent != 'shell', skip, source)
    if not NATIVE_WINDOWS:
        shell = tmux("show-options", "-gv", "default-shell").strip() or "/bin/sh"
        stop_children(name)
    tmux("set-option", "-t", target, "-u", "@cc_slept", check=False)
    if new and agent != "shell":
        if sid:
            tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_sid", sid)
        else:
            tmux("set-option", "-t", f"={PREFIX}{name}:", "-u", "@cc_sid")
        if windows:
            tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_since", str(int(time.time())))
    if NATIVE_WINDOWS:
        from integrations.windows_native import powershell_argv
        tmux("respawn-pane", "-k", "-t", target, "-c", path, "--", *powershell_argv(cmd))
        return
    # A killed TUI can leave mouse reporting and queued input in the old PTY.
    # Respawning resets tmux's terminal modes and runs the command directly,
    # so mouse reports cannot become part of the agent's shell command.
    # An interactive shell puts the agent in the foreground process group;
    # without job control tmux reports bash and the UI treats a running agent as stopped.
    script = "clear; " + (f"{cmd}; " if cmd else "") + "exec " + shlex.quote(shell)
    tmux("respawn-pane", "-k", "-t", target, "-c", path,
         shlex.join([shell, "-lic", script]))
    if cmd and not windows:
        note_containers(name, opt(name, '@cc_containers'))


def kill_terminal_session(name):
    # psmux routes a session-only target to its exact registry entry. Its server-side
    # kill handler compares that target verbatim with the session name.
    target = f"={PREFIX}{name}" if NATIVE_WINDOWS else f"={PREFIX}{name}:"
    tmux("kill-session", "-t", target)


def action_kill(d):
    name = d.get("name", "")
    if session_exists(name):
        source = saved_source(name)
        if NATIVE_WINDOWS:
            with state_lock:
                kill_terminal_session(name)
                state = load_state()
                if state.get("sessions", {}).pop(name, None) is not None:
                    save_state(state)
        else:
            panes = set(tmux("list-panes", "-s", "-t", f"={PREFIX}{name}:", "-F", "#{pane_id}", check=False).split())
            kill_terminal_session(name)
            # What the session sent to the background (servers, emulators, test runs) goes with it.
            threading.Thread(target=stop_session_leftovers, args=(panes,), daemon=True).start()
        if source and source.get("kind") == "lmstudio":
            model_service()
            _model_relay.bindings.remove(source.get("binding"))
    if isinstance(name, str) and NAME_RE.fullmatch(name):
        shutil.rmtree(os.path.join(UPLOAD_DIR, name), ignore_errors=True)
        if not NATIVE_WINDOWS and windows_service().home():
            from integrations.windows import uploads_root
            shutil.rmtree(os.path.join(uploads_root(windows_service().home()), name), ignore_errors=True)
        schedule_service().forget(name)  # A new session with this name must not inherit waiting prompts.
        with input_locks_lock:
            lock = input_locks.get(name)
            if lock is not None and not lock.locked():
                input_locks.pop(name, None)
        with _windows_looks_lock:
            _windows_looks.pop(name, None)


_spend = None
_spend_lock = threading.Lock()


def spend_service():
    global _spend
    from integrations.spend import Spend
    with _spend_lock:
        if _spend is None:
            _spend = Spend(list_sessions, lambda agent, sid: (agent in (*CLAUDE_FAMILY, 'codex') and valid_sid(sid)
                                                               and transcript_path(agent, sid)) or None,
                           agent_starts)
        return _spend


_upkeep = None
_upkeep_lock = threading.Lock()
RESTART_HOLD = 90  # A resumed conversation redraws for a while; that is no work to report as finished.


def upkeep_service():
    global _upkeep
    from integrations.upkeep import Upkeep
    with _upkeep_lock:
        if _upkeep is None:
            _upkeep = Upkeep(list_sessions, network_settings.get, agent_age,
                             lambda name: tmux('capture-pane', '-p', '-e', '-t', f'={PREFIX}{name}:', check=False),
                             session_held, resumable, upkeep_restart, sleep_session)
        return _upkeep


def agent_age(name):
    """Seconds the oldest process under the session's pane has run: the agent, started from the pane's shell."""
    from integrations.leftovers import processes
    pane = tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{pane_pid}', check=False).strip()
    if not pane.isdigit():
        return None
    found = processes(lambda command: subprocess.run(command, capture_output=True, text=True, timeout=20, input='').stdout)
    return max((p['age'] for p in found.values() if p['ppid'] == int(pane)), default=None)


def agent_starts():
    """{session: when the oldest process under its pane started}: the agent, so a restart shows as a new time."""
    from integrations.leftovers import processes
    panes = {}
    for line in tmux('list-panes', '-a', '-F', '#{session_name}\t#{pane_pid}', check=False).splitlines():
        session, _, pid = line.partition('\t')
        if session.startswith(PREFIX) and pid.isdigit():
            panes.setdefault(int(pid), session[len(PREFIX):])
    found = processes(lambda command: subprocess.run(command, capture_output=True, text=True, timeout=20, input='').stdout)
    now, starts = time.time(), {}
    for process in found.values():
        if (name := panes.get(process['ppid'])) is not None:
            starts[name] = min(starts.get(name, now), now - process['age'])
    return {name: int(start) for name, start in starts.items()}


def session_held(name):
    """A question on its screen, a prompt waiting for it, or a limit it is to continue after."""
    status = schedule_service().status(name)
    return bool(status['prompts'] or status['auto_resume'] or status['limit']
                or pending_questions(name) or current_question(name))


def resumable(session):
    try:
        source = saved_source(session['name'])
        if session.get('runtime') == 'windows' and source and source.get('kind') == 'lmstudio':
            return bool(valid_sid(session.get('sid')) and bound_model_profile(source, resume=True))
        return bool(agent_cmd(session['agent'], session.get('sid'), True, session.get('skip'), source=source))
    except (ValueError, KeyError):
        return False


def hold_activity(name):
    created = tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{session_created}', check=False).strip()
    session_activity().hold((name, created), time.time() + RESTART_HOLD)


def upkeep_restart(name):
    hold_activity(name)
    action_restart({'name': name})


def sleep_session(name):
    """Stops the agent and leaves the session with its shell, marked so a tap continues the conversation."""
    hold_activity(name)
    stop_children(name)
    tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_slept', str(int(time.time())))


def action_upkeep_save(d):
    """Only these two, so a gateway can set them on a connected computer without its other settings."""
    current = network_settings.get()
    saved = network_settings.save({**current, 'name': current['name'] or socket.gethostname(),
                                   **{key: d[key] for key in ('sleep_days', 'daily_restart') if key in d}})
    return {key: saved[key] for key in ('sleep_days', 'daily_restart')}


_leftovers = None
_leftovers_lock = threading.Lock()


def leftovers_service():
    global _leftovers
    with _leftovers_lock:
        if _leftovers is None:
            from integrations.leftovers import Leftovers
            _leftovers = Leftovers(lambda *args: tmux(*args, check=False))
        return _leftovers


def stop_session_leftovers(panes):
    time.sleep(1.5)  # The pane's own processes get their hangup first.
    try:
        leftovers_service().stop_panes(panes)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"leftovers of a closed session: {type(error).__name__}", flush=True)


def leftovers_payload():
    if NATIVE_WINDOWS:
        return {'processes': []}
    data = leftovers_service().payload()
    for item in data['processes']:
        item['session'] = item['session'].removeprefix(PREFIX)
    return data


_decisions = None
_decisions_lock = threading.Lock()


def decisions_service():
    global _decisions
    with _decisions_lock:
        if _decisions is None:
            from integrations.decisions import Decisions
            _decisions = Decisions()
        return _decisions


_controller = None
_controller_lock = threading.Lock()


def controller_service():
    global _controller
    with _controller_lock:
        if _controller is None:
            from integrations.controller import Controller
            _controller = Controller(os.path.expanduser('~/.config/cc-panel'), tmux, usage, DEFAULT_LANGUAGE, tr=tray_text, notify=controller_notice, local=local_now, models=controller_models, projects=project_directory.get, vault=vault_service())
            _controller.finds.root = project_directory.get
            _controller.finds.gh = gh
            _controller.finds.remote = remote_repository
            _controller.finds.computer = remote_computer_name
            _controller.watch.talk = watch_conversation
            _controller.watch.private_roots = file_private_roots
        return _controller


def remote_computer_name(deck):
    try:
        return remote_decks.get(deck)['name']
    except (KeyError, ValueError):
        return tray_text('Компьютер')


def remote_repository(deck, path):
    status, _, body = remote_decks.request(deck, 'GET', '/api/controller_repos', None, timeout=15)
    if status != 200:
        raise OSError()
    return next((row['github'] for row in json.loads(body)['repos'] if row['path'] == path), None)


def watch_conversation(source):
    name = source['session']
    if not any(s['name']==name and s['created']==source['created'] for s in list_sessions()):
        raise ValueError('Session')
    snapshot = session_conversation(name)
    if not snapshot.get('supported') or not snapshot.get('revision'):
        raise ValueError('Session')
    return snapshot['turns']


def watch_groups(data):
    from integrations import telegram_groups
    return {'groups':telegram_groups.groups(telegram_service())}


def receive_groups(data):
    from integrations import telegram_groups
    return telegram_groups.receive(controller_service(),data)


def controller_models():
    """Local models a controller may give a step to, this computer's first, named in the owner's words. Asks connected computers."""
    from integrations.local_worker import candidate
    model_service()
    _model_relay.start()
    rows = []
    for profile in worker_profiles():
        try:
            entry = candidate(profile)
        except ValueError:
            continue
        if entry and (paired := profile.get('paired_model')):  # The profile's own name has the computer's glued to it.
            rows.append({**entry, 'busy': profile.get('busy', False), 'leases': profile.get('leases', False), 'name': profile['models'][0]['name'], 'computer': remote_decks.get(paired['deck'])['name']})
        elif entry:
            rows.append({**entry, 'busy': model_busy(entry['id']), 'computer': network_settings.get()['name'] or socket.gethostname()})
    return rows


def controller_notice(text, task):
    """A controller's news as a notification, unless Telegram is on here: it takes them itself (`ProjectRelay`)."""
    try:
        if telegram_service().asks_questions():
            return
    except (OSError, ValueError) as error:
        print(f'Controller notice: {type(error).__name__}', flush=True)
    title, _, body = text.partition('\n')
    try:
        push_service().deliver({'title': title[:200], 'body': [(body[:400],)] if body else [], 'tag': f'controller-{task}'})
    except (OSError, ValueError, RuntimeError) as error:
        print(f'Controller notification: {type(error).__name__}', flush=True)


def decision_counts():
    """Waiting decisions per session name, only for the very session that filed them."""
    try:
        return decisions_service().counts()
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"decisions: {type(error).__name__}", flush=True)
        return {}


def decisions_payload(name):
    """The owner's view: one session's decisions, or every session's on this computer (name '')."""
    if name and not NAME_RE.fullmatch(name):
        raise ValueError("неверное имя сессии")
    sessions = {s["name"]: s for s in list_sessions()}
    items = []
    for item in decisions_service().items(name or None):
        session = sessions.get(item["session"])
        live = bool(session) and session["created"] == item["created"]
        items.append({**{k: item[k] for k in ("id", "session", "key", "question", "context", "options", "status",
                                               "answer", "asked", "sent", "folder")},
                      "live": live, "title": session["title"] if live else item["session"]})
    return {"decisions": items}


def deliver_decisions(name, text, identity):
    """The answers' prompt, queued under the delivery's own name: handed over twice, it is typed once."""
    schedule_service().add(name, text, "idle", identity=identity)


def send_decisions(d):
    sessions = {s["name"]: s["created"] for s in list_sessions()}
    return decisions_service().send(d.get("ids"), lambda name, created: sessions.get(name) == created, deliver_decisions)


_vault = None


def vault_service():
    global _vault
    with _decisions_lock:
        if _vault is None:
            from integrations.vault import Vault
            _vault = Vault()
        return _vault


def vault_take(d):
    """Values for the gateway that copies them to another computer; refused through the page proxy."""
    try:
        return {"values": vault_service().values(d.get("names"))}
    except KeyError as missing:
        raise ValueError(f"Нет на этом компьютере: {missing.args[0]}") from None


def vault_fill(d):
    """Keep a value an agent here asked for and answer its request, so the session hears that it came."""
    from integrations.vault import PREFIX
    name, identity = d.get("name"), d.get("id")
    found = next((item for item in decisions_service().items() if item["id"] == identity), None)
    if not found or found["status"] != "open" or found["key"] != PREFIX + str(name):
        raise ValueError("Этот запрос уже закрыт")
    vault_service().set(name, d.get("value"))
    from integrations.vault import command
    decisions_service().answer(identity, f"Given: {name} is in this computer's vault. Use it by name: "
                                         f"{command()} run {name} -- <command>, or write {name} into a .env with "
                                         f"{command()} write .env {name}. Never print the value.")
    send_decisions({"ids": [identity]})
    return {}


def remote_json(identity, path, payload, timeout=20):
    status, _, body = remote_decks.request(identity, "POST", path, json.dumps(payload).encode(), timeout=timeout)
    try:
        answer = json.loads(body or b"{}")
    except ValueError:
        answer = {}
    if status != 200:
        raise ValueError(answer.get("error") or f"Компьютер ответил {status}")
    return answer


def vault_grant(d):
    """The owner gives a requested secret: pasted, or copied from a computer that has it, panel to panel."""
    name, target, source, value = d.get("name"), d.get("deck") or "", d.get("source") or "", d.get("value")
    if not value:
        names = [name]
        value = (vault_take({"names": names}) if not source else remote_json(source, "/api/vault_take", {"names": names}))[
            "values"][name]
    fill = {"id": d.get("id"), "name": name, "value": value}
    return vault_fill(fill) if not target else remote_json(target, "/api/vault_fill", fill)


def vault_copy(d):
    """A secret from one computer to others the owner chose, panel to panel through this gateway."""
    name, source = d.get("name"), d.get("source") or ""
    targets = d.get("decks")
    if not isinstance(targets, list) or not targets or len(targets) > 32:
        raise ValueError("decks: a list of computers")
    names = [name]
    value = (vault_take({"names": names}) if not source else remote_json(source, "/api/vault_take", {"names": names}))[
        "values"][name]
    done = {}
    for target in targets:
        try:
            if target:
                remote_json(target, "/api/vault_set", {"name": name, "value": value})
            else:
                vault_service().set(name, value)
            done[target] = "ok"
        except (ValueError, OSError) as error:
            done[target] = str(error)[:200]
    return {"done": done}


def skill_home():
    from pathlib import Path
    return Path(os.path.expanduser("~"))


def skill_store():
    from integrations.skill_share import Store
    return Store(skill_home())


def skill_take(d):
    """A skill with its settings files for the gateway; refused through the page proxy."""
    from integrations import skill_share
    return skill_share.take(skill_home(), d.get("name"))


def skill_homes():
    """This computer's home and, on WSL, the Windows profile its Windows agents read skills and keys from."""
    homes = [(skill_home(), "")]
    if not NATIVE_WINDOWS:
        try:
            _, home, _ = windows_skill_context()
        except (ImportError, OSError, ValueError):
            home = None
        if home:
            from pathlib import Path
            homes.append((Path(home), "Windows "))
    return homes


def skill_put(d):
    """The shared skill with its key files into every home here, so Windows agents on WSL get them too."""
    from integrations import skill_share
    done = {"agents": [], "settings": []}
    for home, label in skill_homes():
        if not skill_share.roots(home) and label:
            continue
        result = skill_share.put(home, d.get("name"), d.get("entry"))
        done["agents"] += [label + agent for agent in result["agents"]]
        done["settings"] += [path for path in result["settings"] if path not in done["settings"]]
    return done


def skills_share(d):
    """Keep a computer's skill (with its settings files) as the shared copy on this gateway."""
    deck, name = d.get("deck") or "", d.get("name")
    entry = skill_take(d) if not deck else remote_json(deck, "/api/skill_take", {"name": name})
    return {"shared": skill_store().keep(name, entry, d.get("from") or "")}


def skills_install(d):
    """Put the shared copy on computers the owner chose."""
    entry, done = skill_store().get(d.get("name")), {}
    decks = d.get("decks")
    if not isinstance(decks, list) or not decks or len(decks) > 32:
        raise ValueError("decks: a list of computers")
    for deck in decks:
        try:
            done[deck] = (skill_put({"name": d.get("name"), "entry": entry}) if not deck else
                          remote_json(deck, "/api/skill_put", {"name": d.get("name"), "entry": entry}, timeout=40))
        except (ValueError, OSError) as error:
            done[deck] = {"error": str(error)[:200]}
    return {"done": done}


def redeliver_decisions():
    """Answers whose prompt was claimed but not confirmed queued when the panel stopped."""
    sessions = {s["name"]: s["created"] for s in list_sessions()}
    if decisions_service().redeliver(lambda name, created: sessions.get(name) == created, deliver_decisions):
        print("decisions: answers from before the restart were queued", flush=True)


def attachment_dir(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError("неверное имя сессии")
    return os.path.join(UPLOAD_DIR, name)


def upload_folder(name, filename, project=None):
    """Where a file waits to be sent: to a session, or to a controller's project."""
    if project is not None:
        folder = os.path.join(UPLOAD_DIR, controller_service().drafts(project).name)
    else:
        folder = attachment_dir(name)
        if not session_exists(name):
            raise ValueError("нет такой сессии")
        if (opt(name, "@cc_agent") or "claude") == "shell":
            raise ValueError("файлы можно приложить к Claude или Codex")
    if filename is not None and (not isinstance(filename, str) or not filename or len(filename) > 255
                                 or any(c in filename for c in ("/", "\\", "\0", "\n", "\r"))):
        raise ValueError("неверное имя файла")
    if os.path.islink(UPLOAD_DIR):
        raise ValueError("папка загрузок не должна быть символической ссылкой")
    os.makedirs(UPLOAD_DIR, mode=0o700, exist_ok=True)  # makedirs gives the mode to the last folder only.
    if os.path.islink(folder):
        raise ValueError("папка загрузок не должна быть символической ссылкой")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if os.path.islink(UPLOAD_DIR) or os.path.islink(folder):
        raise ValueError("папка загрузок не должна быть символической ссылкой")
    return folder


def attachment_name(head, filename):
    """Images are recognised by content; anything else keeps its sanitised name."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif head.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif head.startswith((b"GIF87a", b"GIF89a")):
        ext = "gif"
    elif head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        ext = "webp"
    else:
        ext = None
        if not filename:
            raise ValueError("укажите имя файла")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", filename or "file")[-100:]
    return uuid.uuid4().hex + ("." + ext if ext else "--" + safe_name), ext


def action_upload(d):
    name = d.get("name", "")
    filename = d.get("filename")
    folder = upload_folder(name, filename)
    limit = MAX_FILE_BYTES if filename else MAX_IMAGE_BYTES
    encoded = d.get("data", "")
    if not isinstance(encoded, str) or len(encoded) > ((limit + 2) // 3) * 4:
        raise ValueError("файл слишком большой")
    try:
        image = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("неверные данные файла") from None
    if (not image and not filename) or len(image) > limit:
        raise ValueError("файл слишком большой или пустой")
    attachment, ext = attachment_name(image[:16], filename)
    if ext and len(image) > MAX_IMAGE_BYTES:
        raise ValueError("изображение слишком большое (максимум 200 МБ)")
    fd = os.open(os.path.join(folder, attachment), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(image)
    return {"attachment": attachment, "kind": "image" if ext else "file", "size": len(image)}


def store_streamed_upload(name, filename, length, stream, project=None):
    """Raw-body upload: written to disk in chunks, so phones never base64 a large video in memory."""
    if not 0 < length <= MAX_FILE_BYTES:
        raise ValueError("файл слишком большой или пустой")
    folder = upload_folder(name, filename, project)
    partial = os.path.join(folder, ".incoming-" + uuid.uuid4().hex)
    fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            remaining = length
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("загрузка прервана")
                out.write(chunk)
                remaining -= len(chunk)
        with open(partial, "rb") as source:
            head = source.read(16)
        attachment, ext = attachment_name(head, filename)
        os.rename(partial, os.path.join(folder, attachment))
        return {"attachment": attachment, "kind": "image" if ext else "file", "size": length}
    finally:
        if os.path.exists(partial):
            os.unlink(partial)


def attachment_paths(name, attachments):
    if not isinstance(attachments, list) or len(attachments) > 10:
        raise ValueError("можно приложить до 10 файлов")
    folder = attachment_dir(name)
    paths = []
    for attachment in attachments:
        if not isinstance(attachment, str) or not ATTACHMENT_RE.fullmatch(attachment):
            raise ValueError("неверное вложение")
        path = os.path.join(folder, attachment)
        if not os.path.isfile(path) or os.path.islink(path):
            raise ValueError("вложение не найдено; приложите изображение заново")
        paths.append(path)
    return paths


def windows_attachments(name, paths):
    if NATIVE_WINDOWS:
        return paths
    from integrations.windows import share
    home = windows_service().status().get("home")
    if not home:
        raise ValueError("вложения не переданы: папка пользователя Windows не найдена")
    return share(paths, home, name) if paths else []


def action_discard_upload(d):
    for path in attachment_paths(d.get("name", ""), d.get("attachments", [])):
        os.unlink(path)


INCOMING_RE = re.compile(r'\.incoming-[0-9a-f]{32}')


def cleanup_uploads(max_age=7 * 86400):
    """Keep sent images long enough for deferred agent reads, but not forever."""
    home = windows_service().home()
    if home and not NATIVE_WINDOWS:
        from integrations.windows import uploads_root
        cleanup_folder(uploads_root(home), max_age)
    cleanup_folder(UPLOAD_DIR, max_age)


def cleanup_folder(root, max_age):
    if not os.path.isdir(root) or os.path.islink(root):
        return
    cutoff = time.time() - max_age
    with os.scandir(root) as folders:
        for folder in folders:
            if not folder.is_dir(follow_symlinks=False):
                continue
            with os.scandir(folder.path) as entries:
                for entry in entries:
                    # A restart mid-upload leaves its partial file; none takes longer than an hour.
                    partial = INCOMING_RE.fullmatch(entry.name)
                    if ((ATTACHMENT_RE.fullmatch(entry.name) or partial) and entry.is_file(follow_symlinks=False)
                            and entry.stat(follow_symlinks=False).st_mtime < (time.time() - 3600 if partial else cutoff)):
                        os.unlink(entry.path)
            try:
                os.rmdir(folder.path)
            except OSError:
                pass


_paste_raw_supported = None
_paste_lock = threading.Lock()


def paste_to_tmux(name, text, bracketed=True):
    global _paste_raw_supported
    with _paste_lock:
        if _paste_raw_supported is None:
            # tmux 3.7 sanitizes control bytes unless -S is supplied; older tmux
            # rejects that flag. Detect the capability from its command synopsis.
            commands = tmux("list-commands")
            _paste_raw_supported = bool(re.search(r"^paste-buffer[^\n]*\[[^]\n]*S", commands, re.M))
        paste_raw = _paste_raw_supported
    # stdin avoids tmux's option and command-separator parsing of user text.
    buffer = "cc-input-" + uuid.uuid4().hex
    # Paste markers inside the text would end the paste early and turn the rest into keystrokes
    # (Esc, Shift+Tab switching the agent's permission mode); they are never content of a paste.
    if bracketed:
        # Repeated: removing one marker must not join its neighbours into a new one ("\x1b[20\x1b[201~1~").
        while "\x1b[200~" in text or "\x1b[201~" in text:
            text = text.replace("\x1b[200~", "").replace("\x1b[201~", "")
    payload = "\x1b[200~" + text + "\x1b[201~" if bracketed and not NATIVE_WINDOWS else text
    # psmux keeps named buffers on the target session's own server.
    target = f"={PREFIX}{name}:"
    route = ["-t", target] if NATIVE_WINDOWS else []
    options = {} if NATIVE_WINDOWS else {"encoding": "utf-8", "errors": "replace"}
    result = subprocess.run([*TMUX_COMMAND, *route, "load-buffer", "-b", buffer, "-"],
                            input=payload.encode("utf-8") if NATIVE_WINDOWS else payload,
                            capture_output=True, timeout=10, **options, **TMUX_PROCESS)
    if result.returncode:
        raise RuntimeError("Could not prepare terminal input")
    try:
        flags = ["-S"] if paste_raw else []
        if NATIVE_WINDOWS and bracketed:
            # Let psmux deliver brackets using the Windows console mode requested by the pane.
            flags.append("-p")
        tmux("paste-buffer", "-d", "-b", buffer, "-t", target, "-r", *flags)
    finally:
        tmux(*route, "delete-buffer", "-b", buffer, check=False)
    time.sleep(0.2)


def action_send(d):
    name = d.get("name", "")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError("неверное имя сессии")
    with input_locks_lock:
        lock = input_locks.setdefault(name, threading.Lock())
    with lock:
        if d.get("key") is None and asleep(name):
            return wake_and_send(name, d)
        if d.get("key") is None:
            text = d.get('text')
            annotated = local_worker_instruction(name, text)
            if annotated != text:
                d = {**d, 'text': annotated}
        return send_input(d)


def windows_skill_context():
    service = windows_service()
    status = service.status()
    home = status.get('home')
    codex_home = status.get('codex_home')
    return (service, home if isinstance(home, str) else None,
            {'CODEX_HOME': codex_home} if isinstance(codex_home, str) and codex_home else {})


def publish_windows_worker(service):
    from integrations.private_files import read_json
    model_service()
    _model_relay.start()
    service.publish_worker_locator(read_json(_model_relay.config, {}))


def local_leader_skill(agent, runtime=''):
    from integrations import skills
    if agent not in skills.LOCAL_LEADERS:
        return None
    try:
        if runtime == 'windows' and not NATIVE_WINDOWS:
            from integrations.windows import to_windows
            _, home, environ = windows_skill_context()
            path = skills.local_skill(agent, home=home, environ=environ) if home else None
            return to_windows(str(path)) if path else None
        return skills.local_skill(agent)
    except (OSError, ValueError):
        return None


def local_worker_instruction(name, text):
    from integrations import skills
    if not skills.requests_local_worker(text):
        return text
    agent = opt(name, '@cc_agent')
    if agent not in skills.LOCAL_LEADERS:
        return text
    runtime = opt(name, '@cc_runtime') or ''
    cmd = tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{pane_current_command}', check=False).strip()
    if not is_running(agent, cmd, runtime):
        return text
    try:
        if runtime == 'windows' and not NATIVE_WINDOWS:
            publish_windows_worker(windows_service())
        else:
            model_service()
            _model_relay.start()
    except (ImportError, OSError, ValueError):
        print('Local worker relay could not be made ready', flush=True)
    return skills.annotate_local_request(text, local_leader_skill(agent, runtime))


def install_windows_skills():
    from integrations import skills
    try:
        service, home, environ = windows_skill_context()
        if home:
            skills.install(home=home, environ=environ)
            publish_windows_worker(service)
    except (ImportError, OSError, ValueError) as error:
        print(f'Windows skill setup could not be completed: {type(error).__name__}', flush=True)


def asleep(name):
    """The agent upkeep stopped and nothing started since: typing would go to the session's shell."""
    if not (opt(name, "@cc_slept") or "").isdigit() or not session_exists(name):
        return False
    cmd = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:", "#{pane_current_command}", check=False).strip()
    return not is_running(opt(name, "@cc_agent") or "claude", cmd, opt(name, "@cc_runtime") or "")


def wake_and_send(name, d):
    """A message to a sleeping session wakes it and waits, like any held prompt, until the agent is ready."""
    text = d.get("text", "")
    if d.get("attachments"):
        raise ValueError("Агент этой сессии остановлен после долгого простоя. Разбудите его, затем отправьте вложения")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("неверный текст сообщения")
    action_restart({"name": name})
    schedule_service().add(name, text, "idle")
    return {"woke": True}


def send_input(d):
    name = d.get("name", "")
    if not session_exists(name):
        raise ValueError("нет такой сессии")
    key = d.get("key")
    if key is not None and not isinstance(key, str):
        raise ValueError("неверная клавиша")
    if key in ("Escape", "Enter", "C-c", "Up", "Down", "Left", "Right", "S-Left", "S-Right", "Tab", "BTab"):
        tmux("send-keys", "-t", f"={PREFIX}{name}:", key)
    elif key and len(key) == 1 and key in "123456789yn":
        tmux("send-keys", "-t", f"={PREFIX}{name}:", "-l", key)
    else:
        text = d.get("text", "")
        if not isinstance(text, str):
            raise ValueError("неверный текст сообщения")
        paths = attachment_paths(name, d.get("attachments", []))
        agent = opt(name, "@cc_agent") or "claude"
        if paths and agent == "shell":
            raise ValueError("файлы можно приложить к Claude или Codex")
        language = d.get('_language', DEFAULT_LANGUAGE)
        def translated(message):
            if locales is None or language not in {item['code'] for item in locales.available()}:
                return message
            return locales.translate(message, language)
        files = [path for path in paths if "--" in os.path.basename(path)]
        if paths:
            text = (text + translated("\n\nВложения временные: удаляются с сервера через 7 дней после загрузки. "
                    "Если они нужны надолго, сохрани их в подходящем месте в проекте.")).lstrip()
        paths = [path for path in paths if "--" not in os.path.basename(path)]
        if (files or paths) and opt(name, "@cc_runtime") == "windows":
            files, paths = windows_attachments(name, files), windows_attachments(name, paths)
        if files:
            text = (text + translated("\n\nПриложенные файлы (прочитай их с диска):\n") + "\n".join(files)).lstrip()
        if paths and agent == "codex":
            for path in paths:
                paste_to_tmux(name, path)
            if text:
                paste_to_tmux(name, text)
        else:
            if paths:
                text = (text + translated("\n\nПосмотри приложенные изображения:\n") + "\n".join(paths)).lstrip()
            if paths:
                paste_to_tmux(name, text)
            elif text:
                paste_to_tmux(name, text, bracketed=agent != "shell")
        if text or paths:
            wait_for_quiet_screen(name, 4 if paths or files else 1)
        tmux("send-keys", "-t", f"={PREFIX}{name}:", "Enter")


def wait_for_quiet_screen(name, limit):
    # Agents process a paste asynchronously (Claude turns image paths into [Image #N]);
    # an Enter that arrives mid-way is dropped and the message stays in the prompt.
    # Loading an image can pause the screen briefly before the prompt is redrawn, so
    # attachments need a longer stable stretch than plain text.
    deadline, stable_needed = time.monotonic() + limit, 3 if limit > 1 else 1
    previous, stable = None, 0
    while time.monotonic() < deadline:
        screen = tmux("capture-pane", "-p", "-t", f"={PREFIX}{name}:", check=False)
        stable = stable + 1 if screen == previous else 0
        if stable >= stable_needed:
            return
        previous = screen
        time.sleep(0.25)


_gh_cache = {"t": 0, "repos": None}
_gh_cache_lock = threading.Lock()


def gh(*args, timeout=30):
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout, input="")


def github_status():
    return cached("github-status", 15, _github_status)


def _github_status():
    r = gh("api", "user", "--jq", ".login", timeout=15)
    return {"connected": r.returncode == 0, "login": r.stdout.strip() if r.returncode == 0 else None}


def github_repos(refresh=False):
    with _gh_cache_lock:
        if not refresh and _gh_cache["repos"] is not None and time.time() - _gh_cache["t"] < 120:
            return list(_gh_cache["repos"])
    r = gh("api", "--paginate", "user/repos?per_page=100&sort=pushed&affiliation=owner,collaborator,organization_member",
           "--jq", ".[] | [.full_name, .private, .pushed_at, (.description // \"\")] | @tsv", timeout=60)
    if r.returncode:
        raise RuntimeError("GitHub: " + (r.stderr.strip()[-300:] or "ошибка"))
    repos = []
    for line in r.stdout.splitlines():
        full, private, pushed, desc = (line.split("\t") + [""] * 4)[:4]
        repos.append({"full_name": full, "private": private == "true", "pushed_at": pushed, "description": desc})
    repos.sort(key=lambda x: x["pushed_at"], reverse=True)
    with _gh_cache_lock:
        _gh_cache.update(t=time.time(), repos=repos)
    return repos


GH_LOGIN_CMD = ("gh auth login --hostname github.com --git-protocol https --web"
                " && gh auth setup-git"
                " && git config --global user.name \"$(gh api user --jq '.name // .login')\""
                " && git config --global user.email \"$(gh api user --jq '\"\\(.id)+\\(.login)@users.noreply.github.com\"')\""
                " && echo && echo '✅ GitHub подключён. Эту сессию можно закрыть.'")


def action_github_login(d):
    command = GH_LOGIN_CMD
    if NATIVE_WINDOWS:
        command = ("gh auth login --hostname github.com --git-protocol https --web; "
                   "if ($LASTEXITCODE -eq 0) { gh auth setup-git }")
    run_in_session("github-login", command)


def run_in_session(name, command):
    """(Re)create a utility session in $HOME and run a command in it."""
    if session_exists(name):
        kill_terminal_session(name)
    # The typed line goes away once it runs: a Windows command is a screenful of base64 that would bury the output.
    create_session(name, os.path.expanduser("~"), "shell", False,
                   command=command if NATIVE_WINDOWS else "clear; " + command)


def action_agent_install(d):
    agent = d.get("agent")
    if NATIVE_WINDOWS or d.get("runtime") == "windows":
        service = windows_service()
        cmd = service.install_command(agent)
        service.invalidate()
        name = f"install-win-{agent}"
        run_in_session(name, cmd)
        tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_runtime", "windows")
        return {"name": name}
    if agent not in INSTALLERS:
        raise ValueError("неизвестный агент")
    run_in_session(f"install-{agent}", f"{INSTALLERS[agent]} && echo && echo '✅ {AGENTS[agent][0]} установлен/обновлён. Сессию можно закрыть.'")


def local_harnesses():
    windows = local_model_platform() == 'windows'
    if windows:
        agents = windows_service().status().get('agents') or []
        installed = {agent: agent in agents for agent in ('claude', 'pi')}
    else:
        from integrations.pi import executable
        claude = os.path.expanduser('~/.local/bin/claude')
        installed = {'claude': (os.path.isfile(claude) and os.access(claude, os.X_OK)) or bool(shutil.which('claude')),
                     'pi': bool(executable())}
    prefix = 'install-win-' if windows else 'install-'
    return {agent: {'installed': ready, 'session': prefix + agent if not ready and session_exists(prefix + agent) else ''}
            for agent, ready in installed.items()}


def action_local_harnesses(data):
    with _local_harness_lock:
        windows = local_model_platform() == 'windows'
        for agent, status in local_harnesses().items():
            if not status['installed'] and not status['session']:
                request = {'agent': agent}
                if windows:
                    request['runtime'] = 'windows'
                action_agent_install(request)
        return {'harnesses': local_harnesses()}


def local_model_status():
    from integrations.local_recipes import recipes
    platform = local_model_platform()
    return {'platform': platform, 'native': NATIVE_WINDOWS, 'recipes': recipes(platform),
            'state': local_model_service().status(), 'harnesses': local_harnesses(),
            'search': local_search_service().status()}


def local_scan_roots(data):
    from integrations.model_inventory import MAX_CUSTOM_ROOTS
    roots = data.get('roots', [])
    if (not isinstance(roots, list) or len(roots) > MAX_CUSTOM_ROOTS
            or any(not isinstance(path, str) or '\0' in path for path in roots)):
        raise ValueError('Provide up to eight model directory paths')
    return roots


def action_local_inventory(data):
    return {'inventory': local_model_service().scan(local_scan_roots(data))}


def action_local_install(data):
    harnesses = data.get('harnesses', False)
    if type(harnesses) is not bool:
        raise ValueError('Invalid agent installation setting')
    result = {'state': local_model_service().install(data.get('recipe_id'), data.get('gpu_id', ''),
              data.get('candidate_id', ''), local_scan_roots(data))}
    if harnesses:
        try:
            result.update(action_local_harnesses({}))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f'Local agent installers could not start: {type(error).__name__}', flush=True)
            result['harness_error'] = 'Could not start the local agent installers'
    return result


def action_agent_login(d):
    agent = d.get("agent")
    if NATIVE_WINDOWS or d.get("runtime") == "windows":
        service = windows_service()
        cmd = service.login_command(agent)
        service.invalidate()
        name = f"win-{agent}-login"
        run_in_session(name, cmd)
        tmux("set-option", "-t", f"={PREFIX}{name}:", "@cc_runtime", "windows")
        return {"name": name}
    if agent not in LOGINS:
        raise ValueError("неизвестный агент")
    run_in_session(f"{agent}-login", LOGINS[agent])


_version_cache = {}
_version_cache_lock = threading.Lock()


def agent_status(agent):
    from integrations.controller_signin import known
    home = os.path.expanduser("~")
    if agent == "claude-kimi":
        return {**agent_status("claude"), "logged_in": kimi_config.status()["configured"]}
    if agent in cli_agents.CLI:
        path = cli_agents.executable(agent)
        if not path:
            return {"installed": False, "version": None, "logged_in": False}
    else:
        path = kimi_config.executable("kimi") if agent == "kimi" else os.path.join(home, ".local", "bin", agent)
    if agent == "kimi" and not path:
        return {"installed": False, "version": None, "logged_in": kimi_config.status()["configured"]}
    path = path if path and os.path.exists(path) else shutil.which(agent)
    installed = bool(path)
    version = None
    if installed:
        real = os.path.realpath(path)
        key = (real, os.path.getmtime(real))
        with _version_cache_lock:
            hit = _version_cache.get(agent)
        if hit is None or hit[0] != key:  # re-run --version only after an install/update
            try:
                said = subprocess.run([path, "--version"], input="", capture_output=True, text=True, timeout=10).stdout
            except (OSError, subprocess.SubprocessError):
                said = ""  # A program that hangs or will not start is installed without a known version;
                           # remembered below, so the list of agents does not wait for it again.
            v = (said.strip().split() or [None])[-1] if agent == "codex" else (said.split() or [None])[0]
            if agent in cli_agents.CLI:  # "GitHub Copilot CLI 1.0.95." and the like: the number is what matters
                found = re.search(r'\d+\.\d+\.\d+[\w-]*', said)
                v = found.group(0) if found else None
            with _version_cache_lock:
                _version_cache[agent] = (key, v)
            version = v
        else:
            version = hit[1]
    if agent == "kimi":
        return {"installed": installed, "version": version, "logged_in": kimi_config.status()["configured"]}
    if agent == "pi":
        return {"installed": installed, "version": version, "logged_in": installed}
    if agent in cli_agents.CLI:
        return {"installed": installed, "version": version, "logged_in": cli_agents.signed_in(agent)}
    auth = {"claude": os.path.join(home, ".claude", ".credentials.json"),
            "codex": os.path.join(home, ".codex", "auth.json")}[agent]
    logged_in = os.path.exists(auth)
    if agent == "claude" and sys.platform == "darwin" and not logged_in and installed:
        logged_in = bool(cached("claude-keychain", 60, claude_credentials).get("claudeAiOauth", {}).get("accessToken"))
    return {"installed": installed, "version": version, "logged_in": logged_in and not known(agent)}


# ---- server info & subscription limits ---------------------------------------------------
_cache = {}


_usage_store_lock = threading.Lock()


def usage_store_path():
    return os.path.expanduser("~/.config/cc-panel/usage-cache.json")


def stored_value(key):
    try:
        with open(usage_store_path()) as stream:
            item = json.load(stream).get(key)
        return (float(item[0]), item[1]) if isinstance(item, list) and len(item) == 2 and isinstance(item[1], dict) else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def store_value(key, stamp, value):
    with _usage_store_lock:
        try:
            with open(usage_store_path()) as stream:
                data = json.load(stream)
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        data[key] = [stamp, value]
        try:
            kimi_config.atomic_write(usage_store_path(), json.dumps(data))
        except OSError:
            pass  # Losing the copy only costs one extra request after a restart.


_cache_locks = {}
_cache_locks_lock = threading.Lock()


def cached(key, ttl, fn, persist=False):
    """Return fn() cached for ttl seconds; on failure keep serving the last good value (marked stale).

    persist keeps the last good value across panel restarts: updates restart the panel, and an
    empty cache plus a rate-limited first request would otherwise show no data at all."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    # One fetch per key: tabs polling together must not multiply calls to rate-limited endpoints.
    with _cache_locks_lock:
        key_lock = _cache_locks.setdefault(key, threading.Lock())
    with key_lock:
        return _cached_fetch(key, ttl, fn, persist)


def _cached_fetch(key, ttl, fn, persist):
    hit = _cache.get(key)
    if not hit and persist and (hit := stored_value(key)):
        _cache[key] = hit
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        val = fn()
    except Exception as e:  # network/auth errors must not break the panel
        # remember the failure only briefly (max 5 min), so a transient error doesn't stick for the whole ttl
        backoff = min(ttl, 300)
        if isinstance(e, urllib.error.HTTPError) and e.code == 429:
            # An early retry only extends the block and risks the account; honour Retry-After.
            try:
                wait = int(e.headers.get("Retry-After") or 0)
            except (TypeError, ValueError, AttributeError):
                wait = 0
            backoff = min(max(1800, wait), 6 * 3600)
            e.close()
        _cache[key] = (time.time() - ttl + backoff, {**hit[1], "stale": True} if hit and "error" not in hit[1]
                       else {"error": str(e)[:200]})
        return _cache[key][1]
    _cache[key] = (time.time(), val)
    if persist and "error" not in val:
        store_value(key, *_cache[key])
    return val


def http_json(url, headers=None, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "cc-panel", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _semver(v):
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(map(int, m.groups())) if m else None


def version_info(force=False, fresh=False):
    info = {"version": VERSION, "checkout": CHECKOUT, "repo": UPDATE_REPO,
            "can_update": updater.available(HERE, UPDATE_REPO), "job": updater.status(UPDATE_STATE),
            "auto_update": auto_update_service().status()}
    info['incomplete'] = Telegram is None or locales is None
    info['container'] = bool(os.environ.get('AGENT_DECK_CONTAINER'))  # Updated by a new image, not in place.
    info['update_command'] = os.environ.get('AGENT_DECK_UPDATE_COMMAND', '')
    if not UPDATE_REPO:
        return info

    def fetch():
        r = http_json(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",
                      {"Accept": "application/vnd.github+json"}, timeout=8)
        return {"latest": (r.get("tag_name") or "").lstrip("v"), "url": r.get("html_url")}
    with _release_lock:
        if force or (fresh and time.time() - _cache.get("release", (0, None))[0] > 60):
            with _cache_locks_lock:
                release_lock = _cache_locks.setdefault("release", threading.Lock())
            with release_lock:
                _cache.pop("release", None)
        rel = cached("release", 1800, fetch)
    if rel.get("latest"):
        cur, new = _semver(VERSION), _semver(rel["latest"])
        info.update(latest=rel["latest"], url=rel["url"], update=bool(cur and new and (new > cur or (new == cur and Telegram is None))))
    if rel.get("error"):info["release_error"] = "Could not check the latest release"
    return info


def auto_update_idle():
    with action_lock:
        if actions_in_progress:return False
    from integrations import containers
    # A restart would cut a `docker build` or a pull going through this panel in either direction.
    return not containers.busy() and not updater.local_requests_active()


def start_auto_update():
    with action_lock:
        if actions_in_progress or updater.local_requests_active():return {'job':{'phase':'waiting'}}
        return action_update({})


def auto_update_service():
    global _auto_updates
    from integrations.updates import AutoUpdates
    with _auto_updates_lock:
        if _auto_updates is None:
            _auto_updates = AutoUpdates(os.path.expanduser('~/.config/cc-panel/integrations'),
                lambda:version_info(force=True),start_auto_update,
                lambda:updater.available(HERE,UPDATE_REPO),auto_update_idle)
        return _auto_updates


def action_update(d):
    if not updater.available(HERE, UPDATE_REPO):
        raise ValueError("Обновление по кнопке доступно для установленной панели; чекаут обновляется через git")
    os.makedirs(os.path.dirname(UPDATE_STATE), mode=0o700, exist_ok=True)
    fd = updater.lock(UPDATE_STATE)
    if fd is None:
        return {"job": updater.status(UPDATE_STATE)}
    try:
        updater.write_state(UPDATE_STATE, "checking", message="Проверяю последний релиз…")
        # Do not pass passwords or agent credentials to the update process.
        env = {key: value for key, value in os.environ.items()
               if key in {"PATH", "LANG", "LC_ALL", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"}}
        subprocess.Popen([sys.executable, os.path.join(HERE, "updater.py"),
                          "--repo", UPDATE_REPO, "--target", HERE, "--state", UPDATE_STATE,
                          "--url", f"http://{BIND_HOST}:{BIND_PORT}", "--lock-fd", str(fd)],
                         pass_fds=(fd,), start_new_session=True, env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"job": {"phase": "checking", "message": "Проверяю последний релиз…"}}
    except OSError as error:
        updater.write_state(UPDATE_STATE, "error", message="Не удалось запустить обновление")
        raise ValueError("Не удалось запустить обновление") from error
    finally:
        os.close(fd)


def server_info():
    def fetch():
        geo = http_json("https://ipinfo.io/json", timeout=6)
        return {"ip": geo.get("ip"), "country": geo.get("country"), "city": geo.get("city"), "org": geo.get("org")}
    info = dict(cached("geo", 6 * 3600, fetch))
    info.update(hostname=socket.gethostname(), tailscale_ip=BIND_HOST)
    return info


_epoch = usage_limits.epoch


def _read_json_file(path):
    try:
        with open(path) as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def claude_credentials():
    candidates = []
    local_path = os.path.expanduser("~/.claude/.credentials.json")
    if os.path.isfile(local_path):
        candidates.append(_read_json_file(local_path))
    elif sys.platform == "darwin":
        result = subprocess.run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                                capture_output=True, text=True, timeout=5, input="")
        if result.returncode == 0:
            try:
                candidates.append(json.loads(result.stdout))
            except ValueError:
                pass
    win_home = windows_home_dir()
    if win_home:
        win_path = os.path.join(win_home, ".claude", ".credentials.json")
        if os.path.isfile(win_path):
            candidates.append(_read_json_file(win_path))
    valid = [c for c in candidates if isinstance(c, dict) and (c.get("claudeAiOauth") or {}).get("accessToken")]
    if valid:
        return max(valid, key=lambda c: (c.get("claudeAiOauth") or {}).get("expiresAt") or 0)
    return next((c for c in candidates if c), {})


def claude_usage():
    return usage_limits.claude(claude_credentials(), http_json)


def codex_auth_path():
    local_path = os.path.expanduser("~/.codex/auth.json")
    candidates = [local_path]
    win_home = windows_home_dir()
    if win_home:
        candidates.append(os.path.join(win_home, ".codex", "auth.json"))
    with_token = []
    existing = []
    for path in candidates:
        if not os.path.isfile(path):
            continue
        existing.append(path)
        data = _read_json_file(path)
        if (data.get("tokens") or {}).get("access_token"):
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                mtime = 0
            with_token.append((mtime, path))
    if with_token:
        return max(with_token)[1]
    return existing[0] if existing else local_path


def codex_usage():
    return usage_limits.codex(http_json, codex_auth_path())


def kimi_usage():
    return usage_limits.kimi(kimi_config.read().get("key"), http_json)


def antigravity_usage():
    # Its own `/usage`, a few seconds, no conversation and no model call; never an update in the middle.
    program = cli_agents.executable('antigravity')
    wsl_result = None
    if program:
        done = subprocess.run([program, '-p', '/usage', '--output-format', 'json'], input='', capture_output=True, text=True,
                              timeout=60, cwd=os.path.expanduser('~'), env={**os.environ, 'AGY_CLI_DISABLE_AUTO_UPDATE': 'true'})
        wsl_result = usage_limits.antigravity(done.stdout)
        if wsl_result.get("windows"):
            return wsl_result
    win_service = windows_service()
    if win_service.program():
        win_out = win_service.antigravity_usage()
        if win_out:
            win_result = usage_limits.antigravity(win_out)
            if win_result.get("windows") or wsl_result is None:
                return win_result
    return wsl_result or {"error": "Antigravity не вернул лимиты"}


def usage():
    out = {}
    from integrations import windows as win_mod
    win_status = windows_service().status() if win_mod.in_wsl() else {}
    win_signed = win_status.get("signed_in") or {}
    win_agents = win_status.get("agents") or ()
    for agent, fn in (("claude", claude_usage), ("codex", codex_usage), ("kimi", kimi_usage), ("antigravity", antigravity_usage)):
        ready = (agent_status(agent)["logged_in"]
                 or bool(win_signed.get(agent))
                 or (agent == "antigravity" and "antigravity" in win_agents))
        if ready:
            cache_key = f"usage-{agent}"
            if agent == "kimi":
                cache_key += "-" + hashlib.sha256(kimi_config.read().get("key", "").encode()).hexdigest()
            # Anthropic rate-limits the usage endpoint (HTTP 429) that Claude Code itself also polls.
            # Claude quotas are weekly, so a 10-minute view is current enough.
            # Antigravity is a program run, not a request: five minutes keep it rare.
            ttl = {"claude": 600, "antigravity": 300}.get(agent, 60)
            out[agent] = cached(cache_key, ttl, fn, persist=agent != "kimi")
    return out


def action_windows_project_directory(d):
    service = windows_service()
    status = service.status()
    if not status.get("ready") or not status.get("home"):
        raise ValueError(f"Windows недоступен с этого компьютера: {status.get('error') or 'not WSL'}")
    saved = project_directory.save_windows(d.get("directory"), status["home"], status.get("windows_home"))
    return {"directory": saved}


ACTIONS = {
    "check_update": lambda d: version_info(force=True),
    "auto_update": lambda d: {"auto_update":auto_update_service().save(d.get("enabled"))},
    'decks_save': lambda d: {'deck':remote_decks.save(d), **spread_network_soon()},
    'decks_import': lambda d: accept_network(d),
    'decks_link': lambda d: action_decks_link(d),
    'tunnel_invite': lambda d: action_tunnel_invite(d),
    'tunnel_connect': lambda d: action_tunnel_connect(d),
    'tunnel_forget': lambda d: action_tunnel_forget(d),
    'decks_remove': lambda d: remote_decks.remove(d.get('id')),
    'decks_discover': lambda d: {'discovery':remote_decks.discover(d.get('port',8790))},
    'network_save': lambda d: action_network_save(d),
    'pair': lambda d: action_pair(d),
    'lan_save': lambda d: action_lan_save(d),
    'near_save': lambda d: action_near_save(d),
    'near_link': lambda d: action_near_link(d),
    'rename': action_rename,
    'quiet': action_quiet,
    'project_directory': lambda d: {'directory': project_directory.save(d.get('directory'))},
    'windows_project_directory': action_windows_project_directory,
    'lm_save': action_lm_save,
    'lm_probe': lambda d: action_lm_check('probe', d),
    'lm_test': lambda d: action_lm_check('test', d),
    'lm_benchmark': lambda d: action_lm_check('benchmark', d),
    'remote_model_attach': action_remote_model_attach,
    'local_inventory': action_local_inventory,
    'local_install': action_local_install,
    'local_start': lambda d: {'state': local_model_service().start()},
    'local_stop': lambda d: {'state': local_model_service().stop()},
    'local_rollback': lambda d: {'state': local_model_service().rollback()},
    'local_switch': lambda d: {'state': local_model_service().switch(d.get('release'))},
    'local_remove': lambda d: {'state': local_model_service().remove(d.get('release'), d.get('lose_rollback', False))},
    'local_harnesses': action_local_harnesses,
    'local_search_probe': lambda d: {'search': local_search_service().probe()},
    'local_search_install': lambda d: {'search': local_search_service().install()},
    'local_search_stop': lambda d: {'search': local_search_service().stop()},
    'local_search_docker': action_install_docker_desktop,
    'lm_discover': lambda d: {'discovery':model_service().discover(d)},
    'lm_remove': action_lm_remove,
    "kimi_config": lambda d: {"kimi": kimi_config.save(d)}, "provider_save": action_provider_save, "provider_remove": action_provider_remove, "agent_install": action_agent_install, "agent_login": action_agent_login, "github_login": action_github_login, "new": action_new, "restart": action_restart, "kill": action_kill, "send": action_send, "upload": action_upload, "update": action_update, "discard_upload": action_discard_upload,
    "voice_status": lambda d: voice_service().status(), "voice_install": lambda d: voice_service().install(),
    "windows_status": lambda d: {"windows": windows_service().status(again=bool(d.get("again")), saved_projects=project_directory.get_windows())},
    "session_move": action_session_move,
    "transcribe": lambda d: {"text": voice_service().transcribe(d.get("audio"), d.get("language"), d.get("prompt"))}}


def current_question(name, session=None):
    if session is None:
        if not session_exists(name):
            return None
        agent = opt(name, "@cc_agent") or "claude"
        instance = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:",
                        "#{pane_id}:#{pane_pid}:#{@cc_sid}").strip()
    else:
        agent, instance = session.get("agent", "claude"), session.get("instance")
        if instance is None:
            instance = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:",
                            "#{pane_id}:#{pane_pid}:#{@cc_sid}").strip()
    screen = tmux("capture-pane", "-p", "-t", f"={PREFIX}{name}:")
    return parse_question(name, agent, instance, screen)


def scan_questions():
    result = []
    for session in list_sessions(question_metadata=True):
        if session['agent'] == 'shell' or not session['running']:
            continue
        with input_locks_lock:
            lock = input_locks.setdefault(session['name'], threading.Lock())
        with lock:
            # Notifications, Telegram and the inbox show the name the user gave the session.
            label = session.get('title') or session['name']
            structured = pending_questions(session['name'], session['agent'], session.get('sid') or '', session.get('instance'))
            if structured:
                if on_screen(structured):
                    structured = screen_form(structured, current_question(session['name'], session))
                # Several choices are answered only on the page: Telegram and the inbox answer with one tap.
                result.extend(dataclasses.replace(q, label=label) for q in structured if not q.multi)
                continue
            question = current_question(session['name'], session)
            if question and not question.multi:
                result.append(dataclasses.replace(question, label=label))
    return result


transcript_paths = {}
transcript_models = {}
transcript_models_lock = threading.Lock()


transcript_misses = {}
transcript_paths_lock = threading.Lock()


def transcript_path(agent, sid):
    key = (agent, sid)
    with transcript_paths_lock:
        path = transcript_paths.get(key)
    if path and not path.exists():
        with transcript_paths_lock:
            transcript_paths.pop(key, None)
        path = None
    # A miss (new session, deleted file) would otherwise walk every project directory on each 2 s scan.
    with transcript_paths_lock:
        missed_at = transcript_misses.get(key, -60)
    if not path and time.monotonic() - missed_at >= 30:
        from pathlib import Path
        tail = '.codex/sessions' if agent == 'codex' else '.claude/projects'
        # An agent running in Windows keeps its conversations in the Windows user's folder.
        roots = [Path(os.path.expanduser('~')) / tail] + ([Path(windows_service().home()) / tail] if windows_service().home() else [])
        path = next((found for root in roots for found in root.rglob('*' + sid + '*.jsonl')), None)
        with transcript_paths_lock:
            for cache in (transcript_paths, transcript_misses):
                if len(cache) > 1000:
                    cache.clear()  # Ended sessions; the live ones are found again on the next scan.
            if path:
                transcript_paths[key] = path
                transcript_misses.pop(key, None)
            else:
                transcript_misses[key] = time.monotonic()
    return path


def session_model(agent, sid):
    """Model of the latest turn; re-read only when the transcript changes."""
    if agent not in ('codex', 'claude') or not valid_sid(sid):
        return None
    try:
        from integrations.questions import transcript_model
        path = transcript_path(agent, sid)
        if not path:
            return None
        stat = path.stat()
        with transcript_models_lock:
            cached = transcript_models.get(path)
        if cached and cached[0] == (stat.st_mtime_ns, stat.st_size):
            return cached[1]
        # A huge last turn can push the model record out of the tail; keep the previous answer.
        model = transcript_model(path, agent) or (cached[1] if cached else None)
        with transcript_models_lock:
            transcript_models[path] = ((stat.st_mtime_ns, stat.st_size), model)
        return model
    except (ImportError, OSError, ValueError):
        return None


transcript_answers = {}  # (path, name, agent, instance) -> ((mtime, size), questions)
transcript_answers_lock = threading.Lock()


def pending_questions(name, agent=None, sid=None, instance=None, metadata=None):
    """agent and sid: as the session list just read them, so the 2 s scan does not ask tmux again."""
    agent = agent or opt(name, '@cc_agent') or 'claude'
    sid = sid if sid is not None else opt(name, '@cc_sid')
    if metadata is not None:
        metadata.update(agent=agent, sid=sid)
    if agent not in ('codex', *CLAUDE_FAMILY) or not valid_sid(sid):
        return []
    path = transcript_path(agent, sid)
    if not path:
        return []
    if instance is None:
        instance = tmux('display-message', '-p', '-t', f'={PREFIX}{name}:', '#{pane_id}:#{pane_pid}:#{@cc_sid}').strip()
    if metadata is not None:
        metadata['instance'] = instance
    try:
        # The tail of a conversation file is megabytes of JSON: parsed again only when the file changed.
        stat, key = path.stat(), (path, name, agent, instance)
        with transcript_answers_lock:
            kept = transcript_answers.get(key)
        if kept and kept[0] == (stat.st_mtime_ns, stat.st_size):
            return list(kept[1])
        questions = transcript_questions(path, name, agent, instance)
        with transcript_answers_lock:
            if len(transcript_answers) > 200:
                transcript_answers.clear()  # Ended sessions; live ones are parsed again once.
            transcript_answers[key] = ((stat.st_mtime_ns, stat.st_size), list(questions))
        return questions
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return []


FREE_TEXT_OPTION = re.compile(r'(Other\b|Type something|Другое\b|Свой ответ)', re.I)


def session_question(name):
    """The question the web composer offers as buttons: transcript first, then the screen menu."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or not session_exists(name):
        return None
    with input_locks_lock:
        lock = input_locks.setdefault(name, threading.Lock())
    with lock:
        metadata = {}
        pending = pending_questions(name, metadata=metadata)
        if not pending:
            return current_question(name, metadata)
        # Codex's own async question may be hidden behind its composer: its file alone is enough there.
        current = current_question(name, metadata) if len(pending) > 1 or pending[0].agent != 'codex' else None
        shown = screen_form(pending, current)
        found = next((q for q in shown if matches_screen(q, current)), None)
        # Its screen adds the free-text row the file omits; the file keeps the question's identity.
        if found and found is not current:
            return dataclasses.replace(found, shown=current.options)
        return current or (shown[0] if shown else None)


def question_payload(question):
    options = list(question.shown or question.options)
    # Starts a conversation instead of answering: the terminal still offers it.
    if len(options) > 1 and options[-1] == 'Chat about this':
        options.pop()
    payload = {'id': question.fingerprint, 'title': question.title, 'progress': question.progress,
               'selected': question.selected,
               # The page leaves out a title its terminal shows right above it.
               'screen': bool(question.shown) or not question.request_id,
               'options': [{'label': label, 'text': bool(FREE_TEXT_OPTION.match(label))} for label in options]}
    if question.multi:
        payload.update(multi=True, checked=list(question.checked))
    return payload


def questions_payload():
    return {'questions': [{**question_payload(q), 'session': q.session, 'label': q.label, 'agent': q.agent} for q in local_questions()]}


def remote_questions():
    """Questions of connected computers, so one Telegram bot on the gateway serves every machine."""
    return gateway.questions()


def all_questions():
    return local_questions() + remote_questions()


_local_questions_cache = {'at': -10.0, 'items': [], 'refreshing': False}
_local_questions_lock = threading.Condition()


def local_questions():
    return question_snapshot(_local_questions_cache, _local_questions_lock, scan_questions)


_questions_cache = {'at': -10.0, 'items': [], 'refreshing': False}
_questions_lock = threading.Condition()


def shared_questions():
    """One scan every 2 s serves Telegram, notifications and the inbox instead of one each.
    While one thread refreshes, the others get the previous result instead of waiting on slow computers."""
    return question_snapshot(_questions_cache, _questions_lock, all_questions)


def question_snapshot(cache, lock, scan):
    with lock:
        while cache['refreshing'] and cache['at'] < 0:
            lock.wait()  # No result yet: an empty list would look like everything was answered.
        if cache['refreshing'] or time.monotonic() - cache['at'] < 2:
            return list(cache['items'])
        cache['refreshing'] = True
    items = None
    try:
        items = scan()
    finally:
        with lock:
            if items is not None:
                cache.update(items=items, at=time.monotonic())
            cache['refreshing'] = False
            lock.notify_all()
    return list(items)


def inbox_payload():
    items = []
    for q in shared_questions():
        # A connected computer checks its own fingerprint, which travels as `instance`.
        items.append({**question_payload(q), 'id': q.instance if q.deck else q.fingerprint,
                      'session': q.session, 'label': q.label or q.session, 'agent': q.agent, 'deck': q.deck, 'origin': q.origin})
    return {'questions': items}


def answer_any_question(question, index, text=None):
    return gateway.answer(question, index, text) if question.deck else answer_question(question, index, text)


def answer_text(d):
    text = d.get('text')
    if text is None:
        return None
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise ValueError('Введите ответ (до 4000 символов)')
    return text


def action_answer(d):
    index, picks = d.get('index'), d.get('picks')
    if picks is not None:
        if not isinstance(picks, list) or len(picks) > 9 or not all(isinstance(i, int) and not isinstance(i, bool) for i in picks):
            raise ValueError('неверный запрос')
    elif not isinstance(index, int) or isinstance(index, bool):
        raise ValueError('неверный запрос')
    text = answer_text(d)
    question = session_question(d.get('name'))
    # The fingerprint binds the tap to the exact question the user saw.
    if not question or question.fingerprint != d.get('id'):
        raise ValueError('Этот вопрос уже закрыт или изменился. Обновите панель.')
    if question.multi != (picks is not None):
        raise ValueError('Этот вопрос изменился. Обновите панель.')
    if question.multi:
        return answer_choices(question, set(picks), text)
    answer_question(question, index, text)


def answer_question(question, index, text=None):
    with input_locks_lock:
        lock = input_locks.setdefault(question.session, threading.Lock())
    with lock:
        current = current_question(question.session)
        if question.request_id:
            pending = pending_questions(question.session)
            if not any(q.fingerprint == question.fingerprint for q in pending):
                raise ValueError('Этот вопрос уже закрыт или изменился')
            same = [q for q in pending if q.title == question.title and q.options == question.options and q.progress == question.progress]
            if len(same) != 1:
                raise ValueError('В сессии несколько одинаковых вопросов. Ответьте через панель.')
            if question.settled and not matches_screen(question, current):
                return answer_by_message(question, index, text, current)
            if not matches_screen(question, current):
                # Codex async questions can be hidden behind the normal composer.
                if question.agent == 'codex':
                    tmux('send-keys', '-t', f'={PREFIX}{question.session}:', 'S-Left')
                for _ in range(30):
                    time.sleep(.05)
                    current = current_question(question.session)
                    if matches_screen(question, current):
                        break
                    if current and current.progress:
                        tmux('send-keys', '-t', f'={PREFIX}{question.session}:', 'Right')
                    elif current:
                        raise QuestionNotReady('Сначала ответьте на предыдущий вопрос в Telegram, затем повторите нажатие')
                else:
                    raise QuestionNotReady('Не удалось открыть этот вопрос. Повторите нажатие, когда Codex покажет форму.')
            # From this point the terminal overlay is the authority for input.
            question = current
        if not current or current.fingerprint != question.fingerprint:
            raise ValueError('Этот вопрос уже закрыт или изменился. Обновите панель.')
        if not 0 <= index < len(current.options):
            raise ValueError('Неверный вариант ответа')
        free = bool(FREE_TEXT_OPTION.match(current.options[index]))
        if free and text is None:
            raise ValueError('Этот вариант требует ввода текста в панели')
        if text is not None and not free:
            raise ValueError('У этого варианта нет поля для своего ответа')
        delta = index - current.selected
        if delta:
            tmux('send-keys', '-t', f'={PREFIX}{question.session}:', *(['Down' if delta > 0 else 'Up'] * abs(delta)))
            for _ in range(10):
                time.sleep(.05)
                current = current_question(question.session)
                if not current or current.fingerprint != question.fingerprint:
                    raise ValueError('Вопрос изменился до подтверждения ответа')
                if current.selected == index:
                    break
            else:
                raise ValueError('Не удалось выбрать вариант. Ответьте через панель.')
        if text is not None:
            # The highlighted "Other / Type something" row takes typed text; paste keeps exact bytes.
            paste_to_tmux(question.session, text)
        tmux('send-keys', '-t', f'={PREFIX}{question.session}:', 'Enter')


def answer_choices(question, picks, text=None):
    """Sets every checkbox of a question of several choices as picked, types the free text into its row (which
    checks it) and confirms with the "Next"/"Submit" row under them."""
    with input_locks_lock:
        lock = input_locks.setdefault(question.session, threading.Lock())
    with lock:
        current = current_question(question.session)
        if not current or current.fingerprint != question.fingerprint:
            raise ValueError('Этот вопрос уже закрыт или изменился. Обновите панель.')
        count = len(current.options)
        free = count - 1 if count and FREE_TEXT_OPTION.match(current.options[-1]) else None
        if not picks <= set(range(count)) or free in picks:
            raise ValueError('Неверный вариант ответа')
        if text is not None and free is None:
            raise ValueError('У этого вопроса нет поля для своего ответа')
        if not picks and text is None:
            raise ValueError('Отметьте хотя бы один вариант')
        same = lambda q: q and q.multi and q.title == current.title and q.options[:-1] == current.options[:-1]
        for index in range(count):
            if index != free and current.checked[index] != (index in picks):
                current = move_choice(question.session, current, index, same)
                # Space, not Enter: Enter on the free-text row would confirm the question.
                tmux('send-keys', '-t', f'={PREFIX}{question.session}:', 'Space')
                current = wait_question(question.session, lambda q: same(q) and q.checked[index] == (index in picks))
        if text is not None:
            current = move_choice(question.session, current, free, same)
            paste_to_tmux(question.session, text)
            current = wait_question(question.session, lambda q: same(q) and q.checked[free])
        move_choice(question.session, current, count, same)
        tmux('send-keys', '-t', f'={PREFIX}{question.session}:', 'Enter')


def move_choice(session, current, index, same):
    delta = index - current.selected
    if not delta:
        return current
    tmux('send-keys', '-t', f'={PREFIX}{session}:', *(['Down' if delta > 0 else 'Up'] * abs(delta)))
    return wait_question(session, lambda q: same(q) and q.selected == index)


def wait_question(session, done):
    for _ in range(20):
        time.sleep(.05)
        current = current_question(session)
        if done(current):
            return current
    raise ValueError('Не удалось отметить варианты. Ответьте в терминале.')


def answer_by_message(question, index, text, current):
    """Codex ended its turn after an async question: the question is only text on its screen, with no form
    to open, and Codex takes the answer as an ordinary message."""
    if current:
        raise QuestionNotReady('Сначала ответьте на предыдущий вопрос в Telegram, затем повторите нажатие')
    if not 0 <= index < len(question.options):
        raise ValueError('Неверный вариант ответа')
    answer = text.strip() if isinstance(text, str) and text.strip() else question.options[index]
    several = question.progress and not question.progress.endswith('/1')
    send_input({'name': question.session, 'text': f'{question.title}\n{answer}' if several else answer})


telegram_lock = threading.Lock()
telegram_integration = None


def telegram_service():
    global telegram_integration
    if Telegram is None:
        raise ValueError('Нажмите «Доустановить компоненты» в меню обновлений панели')
    with telegram_lock:
        if telegram_integration is None:
            telegram_integration = Telegram(os.path.expanduser('~/.config/cc-panel/integrations'),
                                            shared_questions, answer_any_question, prompt=telegram_prompt)
            from integrations.telegram_decisions import DecisionRelay
            telegram_integration.decisions = DecisionRelay(telegram_integration, every_decision, answer_decision,
                                                           lambda deck: next((d.get('name', '') for d in gateway.connected()
                                                                              if d['id'] == deck), '') if deck else '')
            telegram_integration.refuse = lambda task, message: controller_service().refuse(task, message)
            from integrations.telegram_projects import ProjectRelay
            telegram_integration.projects = ProjectRelay(telegram_integration, every_project, answer_project, stop_project_task,
                                                         project_picture, computer_name, send_reply=reply_project)
        return telegram_integration


def computer_name(deck):
    if not deck:
        return network_settings.get()['name'] or socket.gethostname()
    return next((d.get('name', '') for d in gateway.connected() if d['id'] == deck), '')


def every_project(cursors, back):
    """What projects have for their owner, for Telegram: see `ProjectRelay`. A computer that did not answer is left out."""
    known = {'', *(d['id'] for d in gateway.connected())}
    own = {}
    try:  # First: `back` is counted from now, and a silent computer takes seconds.
        mark, news, *talk = cursors.get('', ('', 0, -1))
        own[''] = controller_service().waiting(mark, news, back, *talk)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f'Telegram projects: {type(error).__name__}', flush=True)
    found, outdated = gateway.projects(cursors, back)
    from integrations import telegram_groups
    bot = telegram_service()
    telegram_groups.maintain(bot,time.time())
    for deck,data in {**own,**found}.items():
        if 'subscriptions' in data:
            try:
                telegram_groups.deliver(bot,deck,data,lambda target,body: remote_json(target,'/api/controller_groups',body,5) if target else receive_groups(body))
            except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
                pass  # The subscription and its delivery position survive an unanswered request.
    return {**own, **found}, outdated, known


def reply_project(deck, body):
    if deck:
        return gateway.confirmed(deck, '/api/controller_reply', body, 'answer', telegram_service().language())
    return controller_service().take_reply(body)


def answer_project(deck, question, action, text):
    if deck:
        return gateway.answer_project(deck, question, action, text, telegram_service().language())
    controller_service().take_answer({'question': question, 'do': action, 'text': text})


def stop_project_task(deck, task):
    if deck:
        return gateway.stop_task(deck, task, telegram_service().language())
    controller_service().act({'id': task, 'do': 'stop'})


def project_picture(deck, news, number):
    return gateway.news_picture(deck, news, number) if deck else controller_service().news_picture(news, number)


def every_decision():
    """{computer id ('' here): its decisions} for Telegram; a computer that did not answer is left out."""
    found = gateway.decisions()
    found[''] = decisions_payload('')['decisions']
    return found


def answer_decision(deck, identity, text):
    if deck:
        return gateway.answer_decision(deck, identity, text)
    decisions_service().answer(identity, text)
    send_decisions({'ids': [identity]})


def telegram_prompt(deck, name, created, text):
    """A Telegram reply to a "finished" message: typed into that very session, here or on a connected computer."""
    sessions = gateway.sessions() if deck else list_sessions()
    found = next((s for s in sessions if s['name'] == name and s.get('deck', '') == deck), None)
    # The creation time tells a session from a later one that got the same name.
    if not found or (created and found.get('created') != created):
        raise ValueError('Эта сессия уже закрыта')
    if any(q.deck == deck and q.session == name for q in shared_questions()):
        raise ValueError('В сессии открыт вопрос: сначала ответьте на него')
    if deck:
        return gateway.send(deck, name, text)
    action_send({'name': name, 'text': text})


def telegram_finished():
    """Lets notifications tell Telegram about finished work; a Telegram failure must not stop them."""
    def wanted():
        try:
            return telegram_service().wants_finished()
        except (OSError, ValueError):
            return False
    return (wanted, lambda message: telegram_service().finished(message), lambda: telegram_service().language(),
            lambda: telegram_service().asks_questions()) if Telegram else None


_backups = None
_backups_lock = threading.Lock()
backup_run_lock = threading.Lock()


def own_instance():
    """This installation's id: how a gateway tells one computer seen on two networks from two computers."""
    try:
        return backup_service().instance_id()
    except (ImportError, OSError, ValueError):
        return ''


pairs = lan.Pairs(os.path.expanduser('~/.config/cc-panel/pairs.json'), owner=lan.fingerprint(COOKIE_KEY))
direct_links = direct.Links()


def action_pair(d):
    return {**pairs.create(), 'instance': own_instance()}


def serve_lan(address):
    server = PanelHTTPServer((address, BIND_PORT), Handler)
    server.daemon_threads = True
    server.lan = True
    return server


lan_listener = lan.Listener(lambda: network_settings.get().get('lan') is True, serve_lan, BIND_HOST)


_tray = None


def tray_service():
    global _tray
    from integrations import tray
    if _tray is None:
        _tray = tray.Tray(os.path.expanduser('~/.config/cc-panel'), HERE), tray.Limits(usage)
    return _tray


def tray_text(text):
    return locales.translate(text, DEFAULT_LANGUAGE) if locales is not None else text


def tray_menu():
    from integrations import tray
    asking = {q.session for q in local_questions()}
    return tray.menu(VERSION, list_sessions(), asking, tray_service()[1].get(), tray_text)


def start_loopback():
    """The panel on 127.0.0.1 and its icon where there is one; elsewhere only the "is it this computer?" answer."""
    from integrations import here, tray
    if not tray.supported():
        return here.start(BIND_HOST, BIND_PORT, own_instance)
    port, service = BIND_PORT, tray_service()[0]
    if BIND_HOST not in here.EVERYWHERE:
        # The second port: DeckAway in WSL may hold the same one on the shared loopback address.
        for port in (BIND_PORT, BIND_PORT + 20):
            try:
                server = PanelHTTPServer(('127.0.0.1', port), Handler)
                break
            except (OSError, OverflowError) as error:
                print(f'Loopback port {port} is not available: {type(error).__name__}', flush=True)
        else:
            return None
        server.daemon_threads = True
        server.local = True
        threading.Thread(target=server.serve_forever, name='deckaway-loopback', daemon=True).start()
    try:
        service.start(port, tray_text)
    except (OSError, ValueError) as error:
        print(f'The DeckAway icon could not start: {type(error).__name__}', flush=True)


def serve_near(address, port, context, kind=None):
    server = (kind or NearServer)((address, port), Handler)
    server.daemon_threads = True
    server.context = context
    return server


near_listener = near.Listener(lambda: network_settings.get().get('near') is True, serve_near, BIND_HOST,
                              near.Certificate(os.path.expanduser('~/.config/cc-panel/tls')),
                              panel=lambda address, port, context: serve_near(address, port, context, SecureServer))


def action_near_save(d):
    """Only the switch, so a gateway can set it on a connected computer without touching its other settings."""
    current = network_settings.get()
    network_settings.save({**current, 'name': current['name'] or socket.gethostname(), 'near': d.get('enabled')})
    # The first certificate can take longer than a gateway waits for an answer.
    return near_listener.sync_later()


def action_near_link(d):
    """A gateway's page asks for the direct address of one session's terminal; None while there is none."""
    address = near_listener.status()['address']
    name = d.get('name')
    if not address or not isinstance(name, str) or not NAME_RE.fullmatch(name) or not session_exists(name):
        return {'url': None}
    return {'url': address + near.link_path(COOKIE_KEY, terminal_epoch(), name, d.get('origin'))}


def server_address(d):
    """This server's public https address for a computer to dial: the one in its settings, else the page's."""
    for candidate in (network_settings.get().get('public_url') or '', d.get('origin') if isinstance(d.get('origin'), str) else ''):
        try:
            return tunnel_client.server_url(candidate)
        except ValueError:
            continue
    raise ValueError('Open this panel at its public https address, or enter that address in the server settings')


def action_tunnel_invite(d):
    url = server_address(d)
    return {'code': tunnel_client.make_code(url, tunnel_invites.create(), network_status()['name']), 'url': url}


def action_tunnel_connect(d):
    """This computer joins a server with the code made there: it dials out from now on."""
    url, secret, name = tunnel_client.parse_code(d.get('code') if isinstance(d.get('code'), str) else '')
    via = tunnel_client.entry_point(d.get('via', ''))
    offer = {'name': network_status()['name'], 'instance': own_instance(), 'at': _tunnel_at, 'pair': pairs.create()}
    credential = tunnel_client.join(url, via, secret, offer, tunnel_links.context)
    tunnel_links.save(url, via, {**credential, 'name': credential['name'] or name})
    return tunnel_links.status()


def action_tunnel_forget(d):
    tunnel_links.forget(d.get('id'))
    return tunnel_links.status()


def action_decks_link(d):
    """A computer this server already reaches gets its own link here too: a way in that needs no Tailscale."""
    identity = d.get('id')
    remote_decks.get(identity)
    code = action_tunnel_invite(d)['code']
    result = remote_json(identity, '/api/tunnel_connect', {'code': code}, timeout=60)
    return {'links': result.get('links', []) if isinstance(result, dict) else []}


def action_network_save(d):
    saved = network_settings.save(d)
    lan_listener.sync()  # The switch acts at once, not at the next check.
    if saved.get('share_network'):
        spread_network_soon()
    return {'network': saved}


_spread_lock = threading.Lock()
SPREAD_EVERY = 6 * 3600


def spread_network():
    """Give every connected computer the connections to all the others and to this one (`share_network`)."""
    from integrations import network_share
    if network_settings.get().get('share_network') is not True or not hasattr(remote_decks, 'profiles'):
        return {}
    if not _spread_lock.acquire(blocking=False):
        return {}
    try:
        own = network_share.own_entry(network_settings.get()['name'] or socket.gethostname(), BIND_HOST, BIND_PORT,
                                      PANEL_USER, PANEL_PASSWORD, own_instance())
        with remote_decks.lock:
            profiles = {key: dict(value) for key, value in remote_decks.profiles.items()}
        everyone, report = network_share.entries(profiles, own), {}
        for identity, profile in profiles.items():
            offer = network_share.for_deck(everyone, identity, profile.get('instance', ''))
            try:
                report[profile['name']] = remote_json(identity, '/api/decks_import', {'decks': offer}, timeout=120)
            except (ValueError, OSError) as error:
                report[profile['name']] = {'error': type(error).__name__}
        # Names and counts only: the offers carry passwords.
        print('share network: ' + '; '.join(f"{name}: +{len(r.get('added', []))}" if 'error' not in r
                                            else f"{name}: {r['error']}" for name, r in report.items()),
              file=sys.stderr, flush=True)
        return report
    finally:
        _spread_lock.release()


def spread_network_soon():
    threading.Thread(target=spread_network, name='deckaway-share-network', daemon=True).start()
    return {}


def spread_network_loop():
    time.sleep(60)
    while True:
        try:
            spread_network()
        except Exception as error:  # A later round retries; the panel must not lose this thread.
            print(f'share network: {type(error).__name__}', file=sys.stderr, flush=True)
        time.sleep(SPREAD_EVERY)


def accept_network(d):
    from integrations import network_share
    if not hasattr(remote_decks, 'profiles'):
        raise ValueError('DeckAway connections are disabled on this computer')
    return network_share.accept(remote_decks, d.get('decks'), own_instance(), f'http://{BIND_HOST}:{BIND_PORT}')


def lan_status():
    if lan.is_lan(BIND_HOST):
        # Installed without Tailscale: the local address is the panel's only one, so there is nothing to switch.
        return {'lan': True, 'lan_address': BIND_HOST, 'lan_found': BIND_HOST, 'port': BIND_PORT, 'fixed': True}
    return {'lan': network_settings.get().get('lan') is True, 'lan_address': lan_listener.status(),
            'lan_found': None if BIND_HOST in ('0.0.0.0', '::') else lan.lan_address(), 'port': BIND_PORT}


def own_lan_address():
    """host:port where this panel answers in the local network now, or None."""
    address = BIND_HOST if lan.is_lan(BIND_HOST) else lan_listener.status()
    return f'{address}:{BIND_PORT}' if address else None


def action_lan_save(d):
    """Only the switch, so a gateway can set it on a connected computer without touching its other settings."""
    if lan.is_lan(BIND_HOST):
        raise ValueError('This computer was installed on its local network address; reinstall it with another BIND_HOST to change that')
    current = network_settings.get()
    network_settings.save({**current, 'name': current['name'] or socket.gethostname(), 'lan': d.get('enabled')})
    lan_listener.sync()
    return lan_status()


def network_status():
    value = network_settings.get()
    everywhere = BIND_HOST in ('0.0.0.0', '::')
    return {**value, 'name': value['name'] or socket.gethostname(), 'bind_host': BIND_HOST, 'bind_port': BIND_PORT,
            'instance': own_instance(),  # A page asks 127.0.0.1 for this id to learn it is open on this computer.
            # Where the panel answers in the local network now, and where it would if switched on.
            'lan_address': lan_listener.status(), 'lan_found': None if everywhere else lan.lan_address()}


def backup_service():
    global _backups
    from integrations.backups import Backups
    with _backups_lock:
        if _backups is None:
            _backups = Backups(os.path.expanduser('~'), lambda: VERSION,
                               lambda: network_settings.get()['name'] or socket.gethostname())
        return _backups


def run_backups():
    """One backup cycle; the gateway (an instance with connected decks) also replicates every machine."""
    from integrations.backups import replicate
    if not backup_run_lock.acquire(blocking=False):
        raise ValueError('Бэкап уже выполняется')
    try:
        if remote_decks.status().get('decks'):
            return replicate(backup_service(), remote_decks)
        backup_service().create()
        return backup_service().report({'started': int(time.time()), 'finished': int(time.time()), 'machines': []})
    finally:
        backup_run_lock.release()


def backup_loop():
    while True:
        time.sleep(900)
        try:
            service = backup_service()
            latest = service.latest() if service.key() else None
            if service.key() and (not latest or time.time() - latest['created'] > 86400):
                run_backups()
        except Exception as error:  # A failed cycle is retried on the next tick and shown in Settings.
            print(f'Backup cycle failed: {error}', flush=True)


def restart_soon():
    # systemd Restart=always / launchd KeepAlive start the panel again with the restored settings;
    # KillMode=process keeps tmux and the agents running.
    threading.Timer(1.5, os._exit, args=(0,)).start()


def backup_blob_payload(query):
    params = parse_qs(query)
    blob = backup_service().read(params.get('origin', [''])[0], int(params.get('created', ['0'])[0] or 0))
    return {'blob': base64.b64encode(blob).decode()}


def action_backup_now(d):
    return {'blob': base64.b64encode(backup_service().create()).decode()}


def action_backup_store(d):
    from integrations.backups import read_meta
    blob = base64.b64decode(str(d.get('blob', '')), validate=True)
    if read_meta(blob)[0]['origin'] == backup_service().instance_id():
        raise ValueError('Этот компьютер сам хранит свои бэкапы')
    return {'meta': backup_service().store(blob)}


def action_backup_restore(d):
    from integrations.backups import remote_json
    if d.get('blob'):
        blob = base64.b64decode(str(d['blob']), validate=True)
    elif d.get('deck'):
        query = urlencode({'origin': d.get('origin', ''), 'created': d.get('created', 0)})
        encoded = remote_json(remote_decks, d['deck'], 'GET', '/api/backup_blob?' + query).get('blob')
        if not isinstance(encoded, str):
            raise ValueError('Компьютер не прислал файл бэкапа')
        blob = base64.b64decode(encoded, validate=True)
    else:
        blob = backup_service().read(d.get('origin'), d.get('created'))
    result = backup_service().restore(blob, d.get('code') or None)
    restart_soon()
    return {'restored': result}


def action_backup_restore_remote(d):
    from integrations.backups import join_remote, remote_json
    blob = backup_service().read(d.get('origin'), d.get('created'))
    join_remote(backup_service(), remote_decks, d.get('deck'))
    return remote_json(remote_decks, d.get('deck'), 'POST', '/api/backup_restore', {'blob': base64.b64encode(blob).decode()})


_push = None
_push_lock = threading.Lock()


def push_sessions():
    """Local sessions plus connected computers' lists (refreshed every 10 s) for notification events."""
    return [{**s, 'deck': ''} for s in list_sessions()] + gateway.sessions()


SUMMARY_WAIT = 30


def finished_summary(deck, name, language, wait=SUMMARY_WAIT, pause=time.sleep):
    """What a session that just finished did: its summary, rewritten now and waited for; None when its
    provider cannot write one in time. An older summary is not used: it describes work still going on."""
    deadline, fresh = time.monotonic() + wait, True
    while True:
        try:
            info = gateway.session_info(deck, name, language, fresh) if deck else session_info(name, language, fresh)
        except Exception:
            return None
        summary = info.get("summary") if isinstance(info.get("summary"), dict) else {}
        if not summary.get("updating"):
            line = summary.get("line")
            return {"line": line, "text": summary.get("text") or "", "title": summary.get("title") or "", "done": summary.get("done") or "", "asks": summary.get("asks") is True} if line and not summary.get("error") else None
        if time.monotonic() >= deadline:
            return None
        fresh = False  # A failed rewrite is not started again on every look.
        pause(2)


def push_service():
    global _push
    from integrations.push import Push
    with _push_lock:
        if _push is None:
            _push = Push(os.path.expanduser('~/.config/cc-panel/integrations'), push_sessions, shared_questions,
                         finished=telegram_finished(), summary=finished_summary)
        return _push


_schedule = None
_schedule_lock = threading.Lock()
_quick_prompts = None
_containers = None


def limit_window_reset(agent):
    """When the provider's full limit window resets, for a limit notice that names no time."""
    provider = {'claude': 'claude', 'codex': 'codex', 'kimi': 'kimi', 'claude-kimi': 'kimi', 'antigravity': 'antigravity'}.get(agent)
    try:
        windows = (usage().get(provider) or {}).get('windows') or []
    except (OSError, ValueError):
        return None
    resets = [w['resets_at'] for w in windows if (w.get('percent') or 0) >= 100 and w.get('resets_at')]
    return min(resets) if resets else None


def schedule_input_lock(name):
    with input_locks_lock:
        return input_locks.setdefault(name, threading.Lock())


def schedule_service():
    global _schedule
    from integrations.schedule import Schedule
    with _schedule_lock:
        if _schedule is None:
            _schedule = Schedule(os.path.expanduser('~/.config/cc-panel/integrations'), list_sessions,
                                 lambda name: tmux('capture-pane', '-p', '-t', f'={PREFIX}{name}:', check=False),
                                 lambda name: bool(pending_questions(name) or current_question(name)),
                                 lambda name, text: send_input({'name': name, 'text': text}), limit_window_reset,
                                 input_lock=schedule_input_lock)
        return _schedule


def quick_prompts():
    global _quick_prompts
    from integrations.quick_prompts import QuickPrompts
    with _schedule_lock:
        if _quick_prompts is None:
            _quick_prompts = QuickPrompts(os.path.expanduser('~/.config/cc-panel/integrations'))
        return _quick_prompts


def containers_service():
    global _containers
    from integrations.containers import Containers
    with _schedule_lock:
        if _containers is None:
            _containers = Containers(os.path.expanduser('~/.config/cc-panel/integrations'),
                                     os.path.expanduser('~/.config/cc-panel/docker'), lambda: remote_decks)
        return _containers


def telegram_duplicates(bot):
    """Connected computers polling the same bot: their questions would arrive twice. The id lets the panel
    turn Telegram off there."""
    def scan():
        return [{'id': deck, 'name': name} for deck, name, state in gateway.telegram_states()
                if state.get('configured') and state.get('enabled') and state.get('bot') == bot]
    result = cached('telegram-duplicates-' + bot, 60, scan) if bot else []
    return result if isinstance(result, list) else []  # cached() reports failures as a dict.


def integration_status():
    if not Telegram:
        return {'telegram': {'available': False}}
    status = telegram_service().status()
    return {'telegram': {**status, 'duplicates': telegram_duplicates(status.get('bot', '')) if status.get('paired') else [],
                         'talkless': [{'id': deck, 'name': name} for deck, name in telegram_service().projects.talkless.items()],
                         'outdated': [{'id': deck, 'name': name} for deck, name in telegram_service().projects.outdated.items()]}}


def is_windows_session(name):
    return bool(isinstance(name, str) and NAME_RE.fullmatch(name) and session_exists(name) and opt(name, "@cc_runtime") == "windows")


def windows_home_dir():
    home = windows_service().home()
    if not home:
        from integrations import windows
        if windows.in_wsl():
            home = windows_service().status().get("home")
    return home


def session_folder(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or not session_exists(name):
        raise ValueError("сессия не найдена")
    folder = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:", "#{session_path}", check=False).strip()
    if NATIVE_WINDOWS:
        folder = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:", "#{pane_current_path}", check=False).strip()
    elif opt(name, "@cc_runtime") == "windows":
        if not folder.startswith("/mnt/"):
            pane = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:", "#{pane_current_path}", check=False).strip()
            folder = pane if pane.startswith("/mnt/") else (windows_home_dir() or folder)
    return folder or os.path.expanduser("~")


def file_errors(work):
    """File problems are answers for the user, not server errors."""
    try:
        return work()
    except PermissionError:
        raise ValueError("Нет прав на этот файл или папку") from None
    except (FileNotFoundError, FileExistsError, IsADirectoryError, NotADirectoryError) as error:
        raise ValueError(str(error) if error.args and isinstance(error.args[0], str) and not error.filename
                         else "Файл или папка недоступны") from None
    except OSError:
        raise ValueError("Файл или папка недоступны") from None  # e.g. a name longer than the file system allows


def normalize_fs_path(path):
    """Accept Windows drive paths (C:\\...) in file and folder operations by translating them to /mnt/<drive>/..."""
    if isinstance(path, str) and path.strip():
        from integrations.windows import WINDOWS, to_linux
        if WINDOWS.match(path.strip()):
            return to_linux(path)
    return path


def file_private_roots():
    if NATIVE_WINDOWS:
        return ()  # files._private reads the Windows process's own LOCALAPPDATA.
    from integrations import files, windows
    if not windows.in_wsl():
        return ()
    status = windows_service().status()
    local = status.get('local_app_data')
    if not local and status.get('home'):
        local = os.path.join(status['home'], 'AppData', 'Local')
    return files.windows_private_roots(local)


def files_payload(query):
    from integrations import files
    name = query.get("name", [""])[0]
    raw = query.get("path", [""])[0]
    win_session = NATIVE_WINDOWS or is_windows_session(name)
    win_home = os.path.expanduser("~") if NATIVE_WINDOWS else windows_home_dir() if win_session else None
    if raw == files.WINDOWS_DRIVES:
        return file_errors(lambda: files.windows_drives(os.path.expanduser("~"), win_home or windows_home_dir()))
    path = normalize_fs_path(raw) if raw else session_folder(name)
    if win_session and not win_home and isinstance(path, str):
        match = re.match(r"^(/mnt/[a-z]/Users/[^/]+)(?:/|\Z)", path, re.I)
        if match:
            win_home = match.group(1)
    return file_errors(lambda: files.listing(os.path.expanduser("~"), path, private_roots=file_private_roots(),
                                             display_home=win_home, windows_mode=win_session))


def file_payload(query):
    from integrations import files
    path = screen_path(query)
    return file_errors(lambda: files.read_text(os.path.expanduser("~"), path, private_roots=file_private_roots()))


def file_preview_payload(query):
    from integrations import files
    path = normalize_fs_path(query.get("path", [""])[0])
    return file_errors(lambda: files.read_preview(os.path.expanduser("~"), path, private_roots=file_private_roots()))


def page_place(query):
    path = screen_path(query)
    return file_errors(lambda: pages.place(os.path.expanduser("~"), path, private_roots=file_private_roots()))


def page_file(site, path):
    return file_errors(lambda: pages.read(os.path.expanduser("~"), site, normalize_fs_path(path), private_roots=file_private_roots()))


def download_file(query):
    from integrations import files
    path = screen_path(query)
    return file_errors(lambda: files.read_download(os.path.expanduser("~"), path, private_roots=file_private_roots()))


def screen_path(query):
    """A path from the session screen may be relative to where its agent works."""
    name, path = query.get("name", [""])[0], query.get("path", [""])[0]
    if isinstance(path, str) and path:
        translated = normalize_fs_path(path)
        if translated != path:
            return translated
        if name and not path.startswith(("/", "~")):
            session_folder(name)  # Checks the session exists.
            cwd = tmux("display-message", "-p", "-t", f"={PREFIX}{name}:", "#{pane_current_path}", check=False).strip()
            path = os.path.join(cwd or os.path.expanduser("~"), path.replace("\\", "/"))
    return path


def scrollback_payload(query):
    from integrations import scrollback
    name = query.get("name", [""])[0]
    if not NAME_RE.fullmatch(name) or not session_exists(name):
        raise ValueError("сессия не найдена")
    try:
        text = tmux("capture-pane", "-p", *join_rows(opt(name, "@cc_runtime")), "-t", f"={PREFIX}{name}:", "-S", "-", "-E", "-",
                    check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("tmux не ответил за 10 секунд; попробуйте ещё раз") from None
    return scrollback.search(text, query.get("q", [""])[0])


def action_file_save(d):
    from integrations import files
    expected = d.get("hash")
    if expected is not None and not isinstance(expected, str):
        raise ValueError("Неверная версия файла")
    path = normalize_fs_path(d.get("path"))
    return file_errors(lambda: files.save_text(os.path.expanduser("~"), path, d.get("content"), expected,
                                               private_roots=file_private_roots()))


def action_file_mkdir(d):
    from integrations import files
    path = normalize_fs_path(d.get("path"))
    return file_errors(lambda: files.make_dir(os.path.expanduser("~"), path, private_roots=file_private_roots()))


def action_open_folder(d):
    from integrations import local_open
    raw = d.get("path")
    path = normalize_fs_path(raw) if isinstance(raw, str) and raw.strip() else session_folder(d.get("name", ""))
    private = file_private_roots()
    options = {'private_roots': private} if private else {}
    return file_errors(lambda: local_open.open_path(os.path.expanduser("~"), path, **options))


def host_capabilities():
    from integrations import local_open, windows
    wsl = windows.in_wsl()
    platform = "windows" if NATIVE_WINDOWS else "macos" if sys.platform == "darwin" else "wsl" if wsl else "linux"
    return {"platform": platform, "wsl": wsl, "can_open_folder": local_open.supported()}


_feature_groups = None
_feature_groups_lock = threading.Lock()


def feature_groups():
    global _feature_groups
    from integrations.feature_groups import FeatureGroups
    with _feature_groups_lock:
        if _feature_groups is None:
            _feature_groups = FeatureGroups(os.path.expanduser("~/.cache/agent-deck/feature-groups"),
                                            grouping_chain, session_folders, language=DEFAULT_LANGUAGE)
        return _feature_groups


_gallery = None
_gallery_lock = threading.Lock()


def gallery():
    global _gallery
    from integrations.gallery import Gallery
    with _gallery_lock:
        if _gallery is None:
            _gallery = Gallery(os.path.expanduser("~/.cache/agent-deck/gallery"))
        return _gallery


_summaries = None
_session_reads = {}
_session_reads_lock = threading.Lock()


def summaries():
    global _summaries
    from integrations.session_info import Summaries
    with _gallery_lock:
        if _summaries is None:
            _summaries = Summaries(os.path.expanduser("~/.cache/agent-deck/summaries"))
        return _summaries


def summary_model(name, agent):
    """A model of the provider this session already talks to, so its conversation goes nowhere new; None
    when that provider cannot be asked (not logged in, no key, the local model is gone)."""
    from integrations.feature_groups import cli_model
    source = saved_source(name)
    kind = "default" if source is None else source.get("kind")
    if kind not in ("default", "kimi", "lmstudio"):
        return None  # An unreadable source may be a local model: its conversation is not sent to a cloud one.
    try:
        if kind == "lmstudio":
            return grouping_model(f"lmstudio:{source.get('profile')}:{source.get('model')}")
        if kind == "kimi" or agent == "claude-kimi":
            return grouping_model("kimi")
    except (ValueError, OSError, KeyError, TypeError):
        return None
    cli = "codex" if agent == "codex" else "claude"
    return cli_model(cli) if agent_status(cli)["logged_in"] else None


def owner_title(name, title):
    """A title its owner gave. Restores before 1.71.2 pinned the session's own name there, which kept the
    model's title away for good; that one is no rename."""
    return '' if title == name else title


def keep_auto_title(name, title):
    """The summary's title becomes the session's shown name, unless its owner named it or switched this off.
    Returns the title in use, '' when the session goes by its own name."""
    from integrations.session_info import clean_title
    wanted = clean_title(title) if network_settings.get().get('auto_titles') is not False and not owner_title(name, opt(name, "@cc_title")) else ''
    if wanted and wanted != opt(name, "@cc_auto_title"):
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_auto_title', wanted, check=False)
    return wanted


def session_info(name, language, fresh=False):
    """How full the open conversation is and its summary; parsed again only when the file changed."""
    agent = opt(name, "@cc_agent") or "claude"
    sid = windows_codex_sid(name, agent, opt(name, "@cc_sid"))
    if agent not in (*CLAUDE_FAMILY, "codex") or not valid_sid(sid):
        return {"supported": False}
    path = transcript_path(agent, sid)
    if not path:
        return {"supported": True, "context": None, "summary": None, "started": None}
    cached = read_conversation(agent, path)
    summary = summaries().get(sid, language, cached[0][1], cached[2], lambda: summary_model(name, agent), fresh)
    summary["title"] = keep_auto_title(name, summary.get("title"))
    return {"supported": True, "context": cached[1], "summary": summary, "started": cached[3] or None}


def read_conversation(agent, path, settle=0):
    """(stamp, context, dialogue, start) of a conversation file, parsed again only when it changed.
    settle: seconds an older parse still answers, so a board of many busy sessions does not reread them all."""
    from integrations.session_info import HEAD, context, dialogue, started, tail_records
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _session_reads_lock:
        cached = _session_reads.get(path)
    if cached and (cached[0] == stamp or time.monotonic() - cached[4] < settle):
        return cached
    kind = "codex" if agent == "codex" else "claude"
    records = tail_records(path)
    # The start never changes once known; only the tail is read again. 0: looked through the whole head
    # and found none, so it is not read again on every change either.
    begun = cached[3] if cached and cached[3] is not None else started(path) or (0 if stat.st_size > HEAD else None)
    cached = (stamp, context(kind, records), dialogue(kind, records), begun, time.monotonic())
    with _session_reads_lock:
        if len(_session_reads) > 200:
            _session_reads.clear()
        _session_reads[path] = cached
    return cached


_digests = None
BOARD_SETTLE = 30


def digests():
    global _digests
    from integrations.board import Digests
    with _gallery_lock:
        if _digests is None:
            _digests = Digests()
        return _digests


def digest_model():
    """Codex Sol on this computer's subscription, or None when Codex is not installed or not signed in."""
    from integrations.board import SOL_MODEL as model
    from integrations.feature_groups import codex_answer
    path = shutil.which("codex") or os.path.expanduser("~/.local/bin/codex")
    if not os.access(path, os.X_OK) or not agent_status("codex")["logged_in"]:
        return None
    return {"label": "Codex · " + model, "complete": lambda prompt: codex_answer(path, model, prompt, subprocess.run)}


def board_session(item, language, digest_on):
    """One tile: the bottom of the screen, the kept summary and context (never a new summary), and the
    screen digest when the owner turned digests on."""
    from integrations.board import screen_tail
    name, agent = item["name"], item["agent"]
    screen = tmux("capture-pane", "-p", *join_rows(item.get("runtime")), "-t", f"={PREFIX}{name}:", "-S", "-80", check=False)
    tile = {**item, "tail": screen_tail(screen)}
    sid = windows_codex_sid(name, agent, item.get("sid")) if item.get("runtime") == "windows" else item.get("sid")
    if agent in (*CLAUDE_FAMILY, "codex") and valid_sid(sid) and (path := transcript_path(agent, sid)):
        try:
            tile["context"] = read_conversation(agent, path, BOARD_SETTLE)[1]
        except (OSError, ValueError):
            pass
        kept = summaries().read(sid, language)
        if kept.get("line"):
            tile["summary"] = {key: kept.get(key) for key in ("line", "done", "at")} | {"asks": kept.get("asks") is True}
    if digest_on:
        tile["digest"] = digests().get(f'{name}:{item["created"]}', language, screen, agent, digest_model)
    return tile


def board_payload(language, digest_on):
    """digest_on: the page asks for it when the gateway's owner turned digests on; the computer of the
    session writes them with its own Codex."""
    items = list_sessions()
    if digest_on:
        digests().forget({f'{s["name"]}:{s["created"]}' for s in items})
    return {"sessions": [board_session(item, language, digest_on) for item in items], "digests": digest_on}


def session_conversation(name):
    """What was said in the open conversation, from the agent's own file: more than the terminal still holds."""
    from integrations.session_info import conversation_snapshot
    agent, sid = opt(name, "@cc_agent") or "claude", opt(name, "@cc_sid")
    if agent not in (*CLAUDE_FAMILY, "codex") or not valid_sid(sid):
        return {"supported": False}
    path = transcript_path(agent, sid)
    return {"supported": True, **(conversation_snapshot("codex" if agent == "codex" else "claude", path)
                                  if path else {"turns": [], "revision": ""})}


def gallery_loop():
    """Keeps every picture a session shows: screens are read again only after they changed."""
    seen, expire_at = {}, 0
    while True:
        try:
            out = tmux("list-sessions", "-F", "#{session_name}\t#{session_activity}\t#{pane_current_path}", check=False)
            for line in out.splitlines():
                full, activity, cwd = (line.split("\t") + ["", ""])[:3]
                if not full.startswith(PREFIX) or seen.get(full) == activity:
                    continue
                seen[full] = activity
                screen = tmux("capture-pane", "-p", "-J", "-t", f"={full}:", "-S", "-2000", check=False)
                gallery().collect(full[len(PREFIX):], screen, cwd or os.path.expanduser("~"), os.path.expanduser("~"))
            if time.time() >= expire_at:
                gallery().expire()
                expire_at = time.time() + 3600
        except Exception as error:  # keep the loop alive whatever happens
            print(f"Gallery: {type(error).__name__}", flush=True)
        time.sleep(5)


def session_folders():
    """Start folders of this computer's sessions: the repositories grouped in the background."""
    out = tmux("list-sessions", "-F", "#{session_name}\t#{session_path}", check=False)
    return list(dict.fromkeys(path for name, _, path in (line.partition("\t") for line in out.splitlines())
                              if name.startswith(PREFIX) and path))


def git_tree(name, wanted):
    """The working tree to show for a session: the one asked for or the one its agent's output names.
    The output stays on the server; only the chosen tree's path is returned."""
    from integrations import git
    folder = session_folder(name)
    output = lambda: tmux("capture-pane", "-p", "-J", "-t", f"={PREFIX}{name}:", "-S", "-3000", check=False)
    return git.choose_tree(folder, wanted if isinstance(wanted, str) else "", output)


def git_payload(route, query, language=DEFAULT_LANGUAGE):
    from integrations import git
    folder, trees = git_tree(query.get("name", [""])[0], query.get("tree", [""])[0])
    if route == "/api/git/log":
        skip = query.get("skip", ["0"])[0]
        page = git.history(folder, int(skip) if skip.isdigit() else -1, ref=query.get("ref", [""])[0])
        return {**page, **(trees or {})}
    if route == "/api/git/commit":
        return git.commit(folder, query.get("sha", [""])[0])
    if route == "/api/git/changes":
        return {**git.changes(folder), **(trees or {})}
    if route == "/api/git/group_diff":
        return git.group_diff(folder, [s for s in query.get("shas", [""])[0].split(",") if s])
    if route == "/api/git/groups":
        return feature_groups().status(folder, language)
    raise ValueError("Agent Deck route not found")


LOCAL_GROUP_TIMEOUT = 900  # A local model on a laptop can take minutes; it costs nothing.


def grouping_chain():
    """Models that group commits, in order: Claude Haiku and Codex Luna on the subscription, Kimi, then
    the first local LM Studio model. Each is tried when the one before fails."""
    from integrations.feature_groups import cli_model
    chain = []
    for agent in ("claude", "codex"):
        if agent_status(agent)["logged_in"] and (model := cli_model(agent)):
            chain.append(model)
    if kimi_config.read().get("key"):
        chain.append(grouping_model("kimi"))
    try:
        local = [f"lmstudio:{p['id']}:{m['id']}" for p in model_profiles().get("profiles", [])
                 if p.get('status') == 'online' or not (p.get('managed_release') or p.get('paired_model'))
                 for m in p.get("models") or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        local = []
    if local:
        chain.append(grouping_model(local[0]))
    return chain


def grouping_model(choice):
    """Kimi or an LM Studio model answering through its HTTP API, no tools at all."""
    from integrations import lmstudio
    if choice == "kimi":
        kimi = kimi_config.read()
        if not kimi.get("key"):
            raise ValueError("Сохраните ключ Kimi в настройках агентов")
        model = kimi.get("model", "k3")
        def complete(prompt):
            answer = lmstudio.request("https://api.kimi.com/coding", "/v1/messages", "POST",
                                      {"model": model, "max_tokens": 8192, "messages": [{"role": "user", "content": prompt}]},
                                      key=kimi["key"], timeout=300)
            return "".join(block.get("text", "") for block in answer.get("content", []) if isinstance(block, dict))
        return {"label": f"Kimi · {model}", "complete": complete}
    match = re.fullmatch(r"lmstudio:([^:]+):(.+)", str(choice))
    if not match:
        raise ValueError("Неизвестная модель для группировки")
    profile = model_service().get(match.group(1))
    model = match.group(2)
    if model not in {item.get("id") for item in profile.get("models") or []}:
        raise ValueError("Этой модели больше нет в профиле LM Studio")
    if descriptor := profile.get('paired_model'):
        if model != descriptor['model']:
            raise ValueError('The model differs from the paired profile')
        return {'label': profile['name'],
                'complete': lambda prompt: remote_models.complete(remote_decks, descriptor, prompt, LOCAL_GROUP_TIMEOUT)}
    def complete(prompt):
        # Grouping needs no reasoning; on a local machine thinking is the difference between seconds and
        # many minutes. LM Studio turns it off with reasoning_effort "none" (ignored by other models).
        with model_request(profile) as verify:
            options = {'verify': verify} if verify is not None else {}
            answer = lmstudio.request(profile["url"], "/v1/chat/completions", "POST",
                                      {"model": model, "temperature": 0.2, "reasoning_effort": "none",
                                       "messages": [{"role": "user", "content": prompt}]},
                                      key=profile.get("key", ""), timeout=LOCAL_GROUP_TIMEOUT, **options)
        return ((answer.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return {"label": f"{model} · {profile.get('name', 'LM Studio')}", "complete": complete}


def action_git_group(d):
    return feature_groups().refresh(git_tree(d.get("name"), d.get("tree"))[0])


def action_git_fetch(d):
    from integrations import git
    return git.fetch(session_folder(d.get("name")))


ACTIONS.update(file_save=action_file_save, file_mkdir=action_file_mkdir, open_folder=action_open_folder,
               git_group=action_git_group, git_fetch=action_git_fetch,
               telegram_config=lambda d: {'telegram': telegram_service().save(d)},
               telegram_pair=lambda d: {'telegram': telegram_service().pair()},
               answer=action_answer, fetch_picture=pictures.action,
               direct_link=lambda d: {'token': direct_links.create(), 'lan': own_lan_address(),
                                      'https': near_listener.status()['panel']},
               decks_direct=lambda d: {'url': remote_decks.direct(d.get('id'))},
               leftovers_stop=lambda d: leftovers_service().stop(d.get('pids')),
               upkeep_save=action_upkeep_save,
               decisions_answer=lambda d: decisions_service().answer(d.get('id'), d.get('answer')),
               decisions_dismiss=lambda d: decisions_service().dismiss(d.get('id')),
               decisions_send=send_decisions,
               vault_set=lambda d: vault_service().set(d.get('name'), d.get('value')),
               controller_project=lambda d: controller_service().save_project(d),
               controller_repo=lambda d: controller_service().add_repo(d),
               controller_find=lambda d: controller_service().finds.act(d),
               controller_prepare=lambda d: controller_service().prepare(d, project_directory.get()),
               controller_say=lambda d: controller_service().say(d),
               controller_watch=lambda d: controller_service().watch.act(d),
               controller_groups=receive_groups, watch_groups=watch_groups,
               controller_act=lambda d: controller_service().act(d),
               controller_reply=lambda d: controller_service().take_reply(d),
               controller_answer=lambda d: controller_service().take_answer(d),
               controller_discard=lambda d: controller_service().discard(d),
               vault_remove=lambda d: vault_service().remove(d.get('name')),
               vault_take=vault_take, vault_fill=vault_fill, vault_grant=vault_grant, vault_copy=vault_copy,
               skill_take=skill_take, skill_put=skill_put,
               skills_share=skills_share, skills_install=skills_install,
               skills_forget=lambda d: {"shared": skill_store().forget(d.get("name"))},
               backup_setup=lambda d: backup_service().setup(d.get('code') or None),
               backup_now=action_backup_now,
               backup_run=lambda d: {'report': run_backups()},
               backup_store=action_backup_store,
               backup_restore=action_backup_restore,
               backup_restore_remote=action_backup_restore_remote,
               push_subscribe=lambda d: push_service().subscribe(d),
               push_unsubscribe=lambda d: push_service().unsubscribe(d.get('id')),
               push_test=lambda d: push_service().test(d.get('id')),
               push_events=lambda d: {'events': push_service().set_events(d)},
               schedule_add=lambda d: schedule_service().add(d.get('name'), d.get('text'), d.get('trigger'), d.get('at')),
               schedule_remove=lambda d: schedule_service().remove(d.get('id')),
               auto_resume=lambda d: schedule_service().set_auto(d.get('name'), d.get('enabled')),
               quick_prompts=lambda d: {'prompts': quick_prompts().save(d.get('prompts'))},
               containers_save=lambda d: {'containers': containers_service().save(d)},
               session_containers=action_session_containers)


class PanelHTTPServer(ThreadingHTTPServer):
    # The default of 5 makes macOS reset connections when a gateway relays a phone's burst of requests.
    request_queue_size = 128
    allow_reuse_address = not NATIVE_WINDOWS
    kept, kept_lock = set(), threading.Lock()

    def keep_open(self, request):
        """The request's connection outlives it (a computer's link, now the hub's)."""
        with self.kept_lock:
            self.kept.add(request)

    def shutdown_request(self, request):
        with self.kept_lock:
            if request in self.kept:
                self.kept.discard(request)
                return
        super().shutdown_request(request)

    def server_bind(self):
        # HTTPServer normally reverse-resolves the bind address here. On macOS
        # this can block startup (including update recovery) waiting on DNS.
        if NATIVE_WINDOWS:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class NearServer(PanelHTTPServer):
    near = True

    def finish_request(self, request, client_address):
        # Runs in the request's own thread: a client that never finishes TLS holds only itself.
        try:
            request = near.handshake(request, self.context)
        except (OSError, ssl.SSLError):
            return
        try:
            super().finish_request(request, client_address)
        finally:
            request.close()  # The plain socket it wraps is detached; this one holds the descriptor.


class SecureServer(NearServer):
    """The whole panel over HTTPS on the Tailscale name: a browser gives the microphone only to a secure page."""
    near = False
    secure = True


class Handler(BaseHTTPRequestHandler):
    server_version = "cc-panel/1.0"
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_error(self, fmt, *args):
        # Browsers and the proxy keep idle connections open; their 30 s timeout is routine, not an error.
        if not fmt.startswith("Request timed out"):
            super().log_error(fmt, *args)

    def log_message(self, fmt, *args):
        # The isolated terminal path is a credential; logs keep the route, never the signature.
        print(f"{self.client_ip()} {hide_capabilities(fmt % args)}", flush=True)

    def log_failure(self, error):
        # Frames and the type only: an exception's text can carry a token or a password from the request.
        frames = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"
                            for f in reversed(traceback.extract_tb(error.__traceback__)))
        path = hide_capabilities(urlsplit(self.path).path)
        print(f"500 {self.command} {path}: {type(error).__name__} at {frames}", file=sys.stderr, flush=True)

    def via_proxy(self):
        try:
            addr = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        server = getattr(self, 'server', None)
        if getattr(server, 'lan', False) or any(getattr(server, kind, False) is True for kind in ('near', 'secure', 'local')):
            # Every local network client has a private address: there it is a stranger, not our proxy.
            return False
        # a proxy on this host (Caddy) connects from our own Tailscale address; tailnet peers have other IPs
        if self.client_address[0] == BIND_HOST:
            return True
        # A panel installed on its local network address: every neighbour there is private, none is our proxy.
        return addr.is_loopback if lan.is_lan(BIND_HOST) else any(addr in net for net in TRUSTED_PROXIES)

    def client_ip(self):
        """Real client IP; behind a trusted proxy take the address the proxy appended (rightmost XFF)."""
        # A connection can fail before any request line, when there are no headers yet.
        headers = getattr(self, "headers", None) or {}
        xff = headers.get("X-Forwarded-For", "") if self.via_proxy() else ""
        return xff.split(",")[-1].strip() or self.client_address[0]

    def is_https(self):
        # Traefik marks secure WebSocket upgrades as wss; their Origin remains https.
        server = getattr(self, 'server', None)
        if getattr(server, 'near', False) is True or getattr(server, 'secure', False) is True:
            return True
        return self.via_proxy() and self.headers.get("X-Forwarded-Proto", "").lower() in ("https", "wss")

    def same_origin(self, required=False):
        origin = self.headers.get("Origin")
        if not origin:
            return not required and self.headers.get("Sec-Fetch-Site") not in ("cross-site", "same-site")
        try:
            parsed = urlsplit(origin)
            host = urlsplit("//" + self.headers.get("Host", ""))
            scheme = "https" if self.is_https() else "http"
            default = 443 if scheme == "https" else 80
            return (parsed.scheme == scheme and parsed.hostname == host.hostname
                    and (parsed.port or default) == (host.port or default)
                    and not parsed.username and not parsed.password and parsed.path in ("", "/"))
        except ValueError:
            return False

    def cookie(self, name):
        # SimpleCookie drops the whole header when any foreign cookie is malformed.
        for part in self.headers.get("Cookie", "").split(";"):
            key, separator, value = part.partition("=")
            if separator and key.strip() == name:
                return value.strip()
        return None

    def browser_cookie_name(self):
        # Cookies are scoped to the host. The native app and WSL panel can use different ports on it.
        return f"{COOKIE}_{BIND_PORT}" if NATIVE_WINDOWS else COOKIE

    def sign_in_cookie(self, browser=False):
        name = self.browser_cookie_name() if browser else COOKIE
        secure = "; Secure" if self.is_https() else ""
        return f"{name}={make_token()}; Path=/; Max-Age={COOKIE_DAYS * 86400}; HttpOnly; SameSite=Lax{secure}"

    def authenticated_token(self):
        if NATIVE_WINDOWS:
            browser = self.cookie(self.browser_cookie_name())
            if token_valid(browser):
                return browser
        service = self.cookie(COOKIE)
        return service if token_valid(service) else None

    def authorized(self):
        if self.authenticated_token():
            return True
        if self.path.startswith("/api/") or self.path.startswith("/t") or self.path.startswith("/deck/"):
            self.send_json(401, {"error": "login required"})
        else:
            self.redirect("/login")
        return False

    def redirect(self, location, cookie=None):
        self.send_response(303)
        self.send_header("Location", location)
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def language(self):
        if locales is None:
            return 'ru'
        allowed = {item['code'] for item in locales.available()}
        choice = self.cookie('cc_lang') or DEFAULT_LANGUAGE
        return choice if choice in allowed else 'en'

    def localized_page(self, page):
        if locales is not None:
            return locales.render_html(page, self.language())
        return page.replace('__PANEL_I18N__', '{"language":"ru","messages":{}}')

    def login_page(self, error="", typed=""):
        with open(os.path.join(HERE, "login.html"), encoding="utf-8") as login_file:
            html = login_file.read()
        html = self.localized_page(html)
        error = locales.translate(error, self.language()) if locales is not None else error
        from integrations.sign_in_help import show_again_command
        html = html.replace("{{ERROR}}", escape_html(error)).replace("{{USER}}", escape_html(typed[:100]))  # Never the real name: it is half of the sign-in.
        html = html.replace("{{SHOW_AGAIN}}", escape_html(show_again_command()))
        self.send_body(200 if not error else 401, html.encode(), "text/html; charset=utf-8")

    def do_login(self):
        ip = self.client_ip()
        if not self.same_origin():
            self.close_connection = True
            return self.send_json(403, {"error": "неверный источник запроса"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 10_000:
                raise ValueError()
        except ValueError:
            self.close_connection = True
            return self.send_json(400, {"error": "неверный размер запроса"})
        if not reserve_login(ip):
            self.close_connection = True
            return self.login_page("Слишком много попыток. Подождите минуту.")
        form = parse_qs(self.read_body(length).decode("utf-8", "replace"))
        user, pwd = form.get("username", [""])[0], form.get("password", [""])[0]
        ok = hmac.compare_digest(user.encode(), PANEL_USER.encode()) & hmac.compare_digest(pwd.encode(), PANEL_PASSWORD.encode())
        if not ok:
            time.sleep(1)
            return self.login_page("Неверный логин или пароль", user if isinstance(user, str) else "")
        release_login(ip)
        self.redirect("/", self.sign_in_cookie(browser=form.get("browser") == ["1"]))

    def here(self):
        from integrations import here
        status, headers, body = here.answer(self.path, own_instance())
        self.send_response(status)
        for name, value in {**headers, 'Content-Type': 'application/json', 'Content-Length': str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def pair_challenge(self):
        query = parse_qs(urlsplit(self.path).query)
        identity, nonce, address = (query.get(k, [''])[0] for k in ('id', 'nonce', 'at'))
        asked = (re.fullmatch(lan.KEY_ID, identity) and re.fullmatch(lan.NONCE, nonce) and re.fullmatch(lan.ADDRESS, address)
                 and lan.own_address(address, self.connection.getsockname()))
        answer = pairs.challenge(identity, nonce, address) if asked else None
        return self.send_json(200, answer) if answer else self.send_json(404, {'error': 'unknown pair key'})

    def tray_answer(self):
        allowed = (self.is_loopback_client() and 'X-Forwarded-For' not in self.headers
                   and tray_service()[0].allowed(self.headers.get('X-DeckAway-Tray'), self.path))
        if not allowed:
            return self.send_json(401, {'error': 'login required'})
        return self.send_json(200, {'token': direct_links.create()} if self.path == '/api/tray_link' else tray_menu())

    def direct_page(self):
        self.send_response(200)
        for name, value in direct.headers(own_lan_address()):
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(direct.PAGE)))
        self.end_headers()
        self.wfile.write(direct.PAGE)

    def pair_login(self):
        """A gateway signs in with the key it got over an earlier signed-in connection instead of the password."""
        return self.keyless_login(lambda data: all(isinstance(data.get(k), str) for k in ('id', 'nonce', 'proof'))
                                  and pairs.accept(data['id'], data['nonce'], data['proof']))

    def tunnel_accept(self):
        """A computer's idle connection: upgraded, then held by the hub until this server needs that computer."""
        found = tunnel.credential(self.headers.get('Authorization'))
        self.close_connection = True
        if not found or not getattr(remote_decks, 'tunnel_allowed', lambda *a: False)(*found):
            # A wrong credential counts as a failed sign-in of that address.
            allowed = reserve_login(self.client_ip())
            return self.send_json(401 if allowed else 429, {'error': 'this server does not know that computer'})
        key = self.headers.get('Sec-WebSocket-Key', '')
        if self.headers.get('Upgrade', '').lower() != 'websocket' or not tunnel.valid_key(key):
            return self.send_json(400, {'error': 'a WebSocket upgrade is required'})
        self.send_response(101)
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', tunnel.accept_key(key))
        self.end_headers()
        self.wfile.flush()
        self.server.keep_open(self.connection)
        tunnel_hub.add(found[0], self.connection)

    def tunnel_join(self):
        """A computer redeems a one-time code made here: it becomes a connection reached through its own link."""
        ip = self.client_ip()
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = -1
        if (not 0 < length <= 8192 or self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json'
                or self.headers.get('Origin')):
            self.close_connection = True
            return self.send_json(400, {'error': 'invalid connection request'})
        if not reserve_login(ip):
            self.close_connection = True
            return self.send_json(429, {'error': 'Too many attempts; wait a minute'})
        try:
            data = json.loads(self.read_body(length))
        except ValueError:
            data = None
        if not isinstance(data, dict) or not tunnel_invites.redeem(data.get('invite')):
            return self.send_json(401, {'error': 'This code is not valid any more; make a new one on the server'})
        release_login(ip)
        try:
            joined = remote_decks.adopt_tunnel(data)
        except ValueError as error:
            return self.send_json(400, {'error': str(error)})
        print(f"tunnel: {str(data.get('name'))[:40]!r} joined", flush=True)
        return self.send_json(200, {'id': joined['id'], 'secret': joined['secret'], 'name': network_status()['name']})

    def keyless_login(self, accept, *, browser=False):
        """A sign-in by something other than the password, under the same limit on attempts."""
        ip = self.client_ip()
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = -1
        if not self.same_origin() or not 0 <= length <= 1000:
            self.close_connection = True
            return self.send_json(403, {'error': 'неверный источник запроса'})
        if not reserve_login(ip):
            self.close_connection = True
            return self.send_json(429, {'error': 'Слишком много попыток. Подождите минуту.'})
        try:
            data = json.loads(self.read_body(length))
            ok = isinstance(data, dict) and bool(accept(data))
        except ValueError:
            ok = False
        if not ok:
            return self.send_json(401, {'error': 'login required'})
        release_login(ip)
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Set-Cookie', self.sign_in_cookie(browser=browser))
        self.end_headers()
        self.wfile.write(body)

    def upload_raw(self):
        global actions_in_progress
        # application/octet-stream is not a CORS-safelisted type: other sites cannot send it without preflight.
        if (not self.same_origin() or self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/octet-stream"):
            self.close_connection = True
            return self.send_json(403, {"error": "разрешены только загрузки из интерфейса панели"})
        query = parse_qs(urlsplit(self.path).query)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= MAX_FILE_BYTES:
            self.close_connection = True
            return self.send_json(413, {"error": "файл или сообщение слишком большое"})
        with action_lock:
            if updater.status(UPDATE_STATE).get("phase") in updater.RUNNING:
                self.close_connection = True
                return self.send_json(503, {"error": "панель обновляется; повторите после завершения"})
            actions_in_progress += 1
        try:
            result = store_streamed_upload(query.get("name", [""])[0], query.get("filename", [None])[0], length, self.rfile,
                                           project=query.get("project", [None])[0])
            self.body_pending = False  # Fully read: the connection can serve the next file.
            return self.send_json(200, {"ok": True, **result})
        except (ValueError, OSError) as error:
            self.close_connection = True
            return self.send_json(400, {"error": str(error) if isinstance(error, ValueError) else "не удалось сохранить файл"})
        finally:
            with action_lock:
                actions_in_progress -= 1

    def serve_session_image(self, query):
        from integrations.images import read_image
        name, path = query.get("name", [""])[0], query.get("path", [""])[0]
        if not NAME_RE.fullmatch(name) or not session_exists(name):
            return self.send_json(404, {"error": "сессия не найдена"})
        target = f"={PREFIX}{name}:"
        screen = tmux("capture-pane", "-p", *join_rows(opt(name, "@cc_runtime")), "-t", target, "-S", "-2000", check=False)
        cwd = tmux("display-message", "-p", "-t", target, "#{pane_current_path}", check=False).strip()
        cache = os.path.expanduser("~/.cache/agent-deck/thumbnails") if query.get("thumb") == ["1"] else None
        try:
            kind, data = read_image(path, cwd or os.path.expanduser("~"), os.path.expanduser("~"), screen, cache)
        except (ValueError, OSError) as error:
            # Off the screen now, or deleted or replaced on disk: the copy the gallery kept still shows.
            kept = gallery().latest(name, path, cwd or os.path.expanduser("~"), os.path.expanduser("~"))
            if kept:
                return self.send_kept_picture(*kept, cache)
            return self.image_error(error, cache)
        return self.send_image(data, kind)

    def image_error(self, error, cache):
        if isinstance(error, FileNotFoundError):
            if cache:
                # Agents mention files that are not there; a thumbnail miss is expected, and an empty
                # answer lets the browser drop it without a red 404 in the console.
                return self.send_body(204, b"", "application/json")
            return self.send_json(404, {"error": str(error)})
        return self.send_json(400, {"error": str(error) if isinstance(error, ValueError) else "Картинка недоступна"})

    def send_kept_picture(self, kind, path, cache=None):
        from integrations.images import thumbnail
        small = thumbnail(path, cache, kind) if cache else None
        return self.send_image(small, "image/jpeg") if small else self.send_image(path.read_bytes(), kind)

    def serve_gallery_picture(self, query):
        name, ident = query.get("name", [""])[0], query.get("id", [""])[0]
        if not re.fullmatch(r"[0-9a-f]{24}", ident):
            return self.send_json(400, {"error": "Картинки нет в галерее"})
        try:
            kind, path = gallery().picture(name, ident)
            cache = os.path.expanduser("~/.cache/agent-deck/thumbnails") if query.get("thumb") == ["1"] else None
            return self.send_kept_picture(kind, path, cache)
        except FileNotFoundError as error:
            return self.send_json(404, {"error": str(error)})
        except (ValueError, OSError):
            return self.send_json(400, {"error": "Картинка недоступна"})

    def send_image(self, data, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=300")
        self.send_header("X-Content-Type-Options", "nosniff")
        # Opened directly, the response is inert: no scripts, no same-origin access.
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.end_headers()
        self.wfile.write(data)

    def send_download(self, filename, data):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename, safe=""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.end_headers()
        self.wfile.write(data)

    def serve_service_worker(self):
        # Kept inside a Python module: a new file under panel/ would be rejected by older updaters.
        from integrations.webpush import SERVICE_WORKER
        body = SERVICE_WORKER.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def serve_static(self):
        with open(os.path.join(HERE, self.path.lstrip("/")), "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", STATIC[self.path])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def serve_panel(self):
        from integrations.page_delivery import pages, accepts_gzip
        plain, compressed, _ = pages.get(PAGE_FILE, (self.language(), locales is not None), self.localized_page)
        encoded = accepts_gzip(self.headers.get('Accept-Encoding', ''))
        return self.send_body(200, compressed if encoded else plain, 'text/html; charset=utf-8',
                              {'Vary': 'Accept-Encoding, Cookie', **({'Content-Encoding': 'gzip'} if encoded else {})})

    def send_body(self, code, body, ctype, headers=None):
        self.send_response(code)
        if code != 204:
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if code != 204 and ctype.startswith("text/html"):
            for name, value in FRAME_HEADERS:
                self.send_header(name, value)
        self.end_headers()
        if code != 204 and body:
            self.wfile.write(body)

    def send_json(self, code, obj):
        if locales is not None:
            obj = locales.response(obj, self.language())
        self.send_body(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def framing_rejected(self):
        """Unframed or unread bodies would be parsed as the next keep-alive request."""
        lengths = self.headers.get_all("Content-Length") or []
        if "Transfer-Encoding" in self.headers:
            code, error = 411, "Transfer-Encoding is not supported; send the request with Content-Length"
        elif len(lengths) > 1 or (lengths and not re.fullmatch(r"\d{1,12}", lengths[0].strip())):
            code, error = 400, "неверный размер запроса"
        else:
            self.body_pending = bool(lengths) and int(lengths[0]) > 0
            return False
        self.close_connection = True
        self.send_json(code, {"error": error})
        return True

    def read_body(self, length):
        body = self.rfile.read(length)
        self.body_pending = len(body) != length
        return body

    def handle_safely(self, handler):
        if self.framing_rejected():
            return
        if getattr(getattr(self, 'server', None), 'near', False) is True:
            handler = self.near_request  # That door serves terminals under a signed path and nothing else.
        try:
            return handler()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.log_failure(error)
            self.close_connection = True
            self.send_json(500, {"error": "не удалось обработать запрос"})
        finally:
            if getattr(self, "body_pending", False):
                self.close_connection = True

    def is_loopback_client(self):
        try:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
        except (ValueError, IndexError, TypeError):
            return False

    def do_OPTIONS(self):
        return self.handle_safely(self.options_request)

    def options_request(self):
        if self.path.startswith('/api/here?') and self.is_loopback_client() and 'X-Forwarded-For' not in self.headers:
            from integrations import here
            self.send_response(204)
            for name, value in {**here.OPEN, 'Access-Control-Allow-Methods': 'GET'}.items():
                self.send_header(name, value)
            self.end_headers()
            return
        self.send_json(405, {"error": "method not allowed"})

    def do_GET(self):
        return self.handle_safely(self.get_request)

    def get_request(self):
        if self.path == '/api/locales':
            return self.send_json(200, {'languages': locales.available() if locales is not None else [{'code': 'ru', 'name': 'Русский'}]})
        if self.path in STATIC:
            return self.serve_static()
        if self.path == "/sw.js":
            return self.serve_service_worker()
        if self.path == "/login":
            return self.login_page()
        if self.path == '/api/hello' and 'X-Forwarded-For' not in self.headers:  # Not through a public domain's proxy.
            # What a search of the network may know without signing in: that this is a panel, and which one.
            return self.send_json(200, {'app': 'away-deck', 'id': own_instance(), 'name': network_status()['name']})
        if self.path.startswith('/api/pair_challenge?'):
            return self.pair_challenge()
        if self.path == '/api/tunnel':
            return self.tunnel_accept()  # Authorized by the link's own credential.
        if self.path == '/direct':
            return self.direct_page()
        if self.path.startswith('/api/here?') and self.is_loopback_client() and 'X-Forwarded-For' not in self.headers:
            return self.here()  # A panel listening on every address answers the loopback question itself.
        if self.path in ('/api/tray', '/api/tray_link'):
            return self.tray_answer()  # Authorized by the icon's own proof.
        if ISOLATED_ROUTE.match(self.path):
            return self.proxy_isolated_terminal()  # Authorized by its signed path, not by the cookie.
        if self.path.startswith('/h/'):
            return self.serve_page()  # The same: a sandboxed page's own requests carry no cookie.
        if not self.authorized():
            return
        if self.path.startswith('/deck/'):
            return self.proxy_deck()
        if self.path == '/api/decks':
            return self.send_json(200, remote_decks.status())
        if self.path == '/api/network':
            return self.send_json(200, network_status())
        if self.path == '/api/lan':
            return self.send_json(200, lan_status())
        if self.path == '/api/near':
            return self.send_json(200, near_listener.status())
        if self.path == '/api/tunnels':
            return self.send_json(200, tunnel_links.status())
        if self.path.startswith("/t/") or self.path == "/t":
            return self.proxy_tty()
        if self.path == "/api/docker_tunnel":
            return self.docker_tunnel()
        # Notification links open the page as /?deck=<id>#<session>.
        if urlsplit(self.path).path in ("/", "/index.html"):
            return self.serve_panel()
        if self.path == "/api/ui-version":
            with open(PAGE_FILE, "rb") as f:
                revision = hashlib.sha256(f.read()).hexdigest()
            return self.send_json(200, {"revision": revision})
        parsed = urlsplit(self.path)
        if parsed.path == "/api/sessions":
            preview_name = parse_qs(parsed.query).get("preview", [None])[0]
            revision = parse_qs(parsed.query).get("preview_revision", [None])[0]
            return self.send_json(200, {"sessions": list_sessions(preview_name, revision), "host": host_capabilities()})
        if parsed.path == "/api/screen_stream":
            return self.screen_stream(parse_qs(parsed.query).get("name", [""])[0])
        if parsed.path == "/api/board":
            # Through a gateway the page's language cookie stays behind, so the page names it.
            query = parse_qs(parsed.query)
            language = query.get("language", [""])[0]
            allowed = {item["code"] for item in locales.available()} if locales is not None else set()
            return self.send_json(200, board_payload(language if language in allowed else self.language(),
                                                     query.get("digests", [""])[0] == "1"))
        if parsed.path == "/api/image":
            return self.serve_session_image(parse_qs(parsed.query))
        if parsed.path == "/api/session_info":
            name = parse_qs(parsed.query).get("name", [""])[0]
            if not NAME_RE.fullmatch(name) or not session_exists(name):
                return self.send_json(404, {"error": "сессия не найдена"})
            try:
                # A gateway asks for a notification: in the reader's language and without the usual pause.
                query = parse_qs(parsed.query)
                language = query.get("language", [""])[0]
                allowed = {item["code"] for item in locales.available()} if locales is not None else set()
                return self.send_json(200, session_info(name, language if language in allowed else self.language(),
                                                        query.get("fresh", [""])[0] == "1"))
            except (OSError, ValueError) as error:
                return self.send_json(500, {"error": f"Не удалось прочитать разговор сессии: {type(error).__name__}"})
        if parsed.path == "/api/conversation":
            name = parse_qs(parsed.query).get("name", [""])[0]
            if not NAME_RE.fullmatch(name) or not session_exists(name):
                return self.send_json(404, {"error": "сессия не найдена"})
            try:
                return self.send_json(200, session_conversation(name))
            except (OSError, ValueError) as error:
                return self.send_json(500, {"error": f"Не удалось прочитать разговор сессии: {type(error).__name__}"})
        if parsed.path in ("/api/skills", "/api/skills_shared"):
            from integrations import skill_share
            try:
                if parsed.path == "/api/skills":
                    return self.send_json(200, {"skills": skill_share.installed_everywhere(skill_homes())})
                return self.send_json(200, {"skills": skill_store().list()})
            except (ValueError, OSError) as error:
                return self.send_json(400, {"error": f"Не удалось прочитать скиллы: {type(error).__name__}"})
        if parsed.path == "/api/vault":
            try:
                return self.send_json(200, {"names": vault_service().names()})
            except (ValueError, OSError):
                return self.send_json(400, {"error": "Не удалось прочитать секреты"})
        if parsed.path in ("/api/controllers", "/api/controller_finds", "/api/controller", "/api/controller_offer", "/api/controller_repos", "/api/controller_log", "/api/controller_shot", "/api/controller_file",
                           "/api/controller_waiting", "/api/controller_news_picture"):
            return self.controller_request(parsed.path, parse_qs(parsed.query))
        if parsed.path == "/api/decisions":
            try:
                return self.send_json(200, decisions_payload(parse_qs(parsed.query).get("name", [""])[0]))
            except (ValueError, OSError, sqlite3.Error) as error:
                return self.send_json(400, {"error": str(error) if isinstance(error, ValueError) else "Не удалось прочитать вопросы"})
        if parsed.path == "/api/gallery":
            try:
                return self.send_json(200, {"items": gallery().items(parse_qs(parsed.query).get("name", [""])[0])})
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
        if parsed.path == "/api/gallery_image":
            return self.serve_gallery_picture(parse_qs(parsed.query))
        if parsed.path == "/api/download":
            try:
                return self.send_download(*download_file(parse_qs(parsed.query)))
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
        if parsed.path in ("/api/page_link", "/api/page_place", "/api/page_file"):
            return self.page_request(parsed.path, parse_qs(parsed.query))
        if parsed.path.startswith("/api/git/"):
            try:
                return self.send_json(200, git_payload(parsed.path, parse_qs(parsed.query), self.language()))
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                return self.send_json(400, {"error": str(error) if isinstance(error, ValueError) else "git не ответил"})
        if parsed.path in ("/api/files", "/api/file", "/api/file_preview", "/api/scrollback"):
            try:
                load = {"/api/files": files_payload, "/api/file": file_payload, "/api/file_preview": file_preview_payload,
                        "/api/scrollback": scrollback_payload}[parsed.path]
                return self.send_json(200, load(parse_qs(parsed.query)))
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
        if parsed.path == "/api/push":
            return self.send_json(200, push_service().status())
        if parsed.path == "/api/schedule":
            return self.send_json(200, schedule_service().status(parse_qs(parsed.query).get("name", [""])[0]))
        if parsed.path == "/api/quick_prompts":
            return self.send_json(200, {"prompts": quick_prompts().list()})
        if parsed.path == "/api/containers":
            fresh = parse_qs(parsed.query).get("fresh", [""])[0] == "1"
            return self.send_json(200, containers_service().refresh() if fresh else containers_service().status())
        if parsed.path == "/api/backups":
            return self.send_json(200, backup_service().status())
        if parsed.path == "/api/backup_blob":
            try:
                return self.send_json(200, backup_blob_payload(parsed.query))
            except ValueError as error:
                return self.send_json(404, {"error": str(error)})
        if parsed.path == "/api/inbox":
            return self.send_json(200, inbox_payload())
        if parsed.path == "/api/questions":
            return self.send_json(200, questions_payload())
        if parsed.path == "/api/question":
            question = session_question(parse_qs(parsed.query).get("name", [None])[0])
            return self.send_json(200, {"question": question_payload(question) if question else None})
        if self.path == "/api/usage":
            return self.send_json(200, usage())
        if self.path in ("/api/version", "/api/version?fresh=1"):
            # Settings → Network asks for a fresh release check, at most once a minute (GitHub rate limits).
            return self.send_json(200, version_info(fresh=self.path.endswith("fresh=1")))
        if self.path == "/api/leftovers":
            return self.send_json(200, leftovers_payload())
        if self.path == "/api/upkeep":
            settings = network_settings.get()
            return self.send_json(200, {key: settings[key] for key in ('sleep_days', 'daily_restart')})
        if self.path == "/api/server-metrics":
            return self.send_json(200, server_metrics())
        if self.path == "/api/server":
            return self.send_json(200, server_info())
        if self.path == "/api/agents":
            return self.send_json(200, {**{a: agent_status(a) for a in (*INSTALLERS, "claude-kimi")}, "kimi_config": kimi_config.status(), "providers": provider_store().public()})
        if self.path == '/api/local_inference':
            try:
                return self.send_json(200, local_model_status())
            except (ImportError, ValueError, OSError) as error:
                self.log_failure(error)
                return self.send_json(503, {'error': 'Local model settings are unavailable'})
        if self.path == '/api/local_load':
            try:
                return self.send_json(200, local_load_status())
            except (ImportError, ValueError, OSError) as error:
                self.log_failure(error)
                return self.send_json(503, {'error': 'Local model load is unavailable'})
        if self.path == '/api/local_now':
            return self.send_json(200, local_now())
        if self.path == '/api/lmstudio':
            try:
                return self.send_json(200, model_profiles())
            except (ValueError, OSError):
                return self.send_json(200, {'available':False,'profiles':[],'discovery':{'phase':'idle','results':[]}})
        if self.path == '/api/model_catalog':
            instance = own_instance()
            if not remote_models.valid_id(instance):
                return self.send_json(503, {'error': 'This installation has no model catalog identity'})
            models, _ = published_models()
            name = network_settings.get()['name'] or socket.gethostname()
            for row in models:
                if model_busy(row['profile']):
                    row['busy'] = True
            return self.send_json(200, {'instance': instance, 'name': name, 'models': models, 'leases': True})
        if self.path == '/api/remote_models':
            return self.send_json(200, remote_models.catalog_listing(remote_decks))
        if self.path == "/api/integrations":
            return self.send_json(200, integration_status())
        if self.path == "/api/github/status":
            return self.send_json(200, github_status())
        if self.path.startswith("/api/github/repos"):
            try:
                return self.send_json(200, {"repos": github_repos("refresh=1" in self.path)})
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                return self.send_json(502, {"error": str(e)})
        if self.path == "/api/project_directory":
            return self.send_json(200, {"directory": project_directory.get()})
        if urlsplit(self.path).path == "/api/projects":
            query = parse_qs(urlsplit(self.path).query)
            if query.get("runtime", [""])[0] == "windows":
                folders, root = windows_project_folders()
                return self.send_json(200, {"projects": sorted(f["name"] for f in folders), "folders": folders, "root": root})
            folders = project_folders(project_directory.get())
            # "projects" (names only) is what pages before 1.70 read.
            return self.send_json(200, {"projects": sorted(f["name"] for f in folders), "folders": folders,
                                        "root": project_directory.get()})
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        return self.handle_safely(self.post_request)

    def post_request(self):
        global actions_in_progress
        if self.path == "/login":
            return self.do_login()
        if self.path == '/api/pair_login':
            return self.pair_login()
        if self.path == '/api/tunnel_join':
            return self.tunnel_join()
        if self.path == '/api/direct_login':
            return self.keyless_login(lambda data: direct_links.redeem(data.get('token')), browser=True)
        if self.path == "/logout":
            if not self.same_origin():
                self.close_connection = True
                return self.send_json(403, {"error": "неверный источник запроса"})
            try:
                # Only the signed-in owner ends the links: anyone who reaches the port can call this.
                if token := self.authenticated_token():
                    revoke_terminal_links()
                    end_sign_in(token)
            except (OSError, ValueError):
                pass  # Logging out must work even when the settings folder is read-only.
            return self.redirect("/login", f"{self.browser_cookie_name()}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
        if not self.authorized():
            return
        if self.path in remote_models.PROVIDER_ROUTES:
            return self.model_provider_request(remote_models.PROVIDER_ROUTES[self.path])
        if self.path.startswith('/deck/'):
            return self.proxy_deck()
        if urlsplit(self.path).path == "/api/upload_raw":
            return self.upload_raw()
        m = re.match(r"^/api/(\w+)$", self.path)
        if not m or m.group(1) not in ACTIONS:
            return self.send_json(404, {"error": "not found"})
        if (not self.same_origin() or self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json"):
            self.close_connection = True
            return self.send_json(403, {"error": "разрешены только JSON-запросы из интерфейса панели"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            limit = ((MAX_FILE_BYTES + 2) // 3) * 4 + 10_000 if m.group(1) == "upload" else 1_000_000
            if length < 0 or length > limit:
                self.close_connection = True
                return self.send_json(413, {"error": "файл или сообщение слишком большое"})
            data = json.loads(self.read_body(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("неверный запрос")
            action = m.group(1)
            if action == 'send':
                data['_language'] = self.language()
            with action_lock:
                if action == "update":
                    if actions_in_progress:
                        raise ValueError("Дождитесь окончания отправки или другой операции")
                    result = ACTIONS[action](data)
                else:
                    if updater.status(UPDATE_STATE).get("phase") in updater.RUNNING:
                        return self.send_json(503, {"error": "панель обновляется; повторите после завершения"})
                    actions_in_progress += 1
            if action != "update":
                try:
                    result = ACTIONS[action](data)
                finally:
                    with action_lock:
                        actions_in_progress -= 1
            self.send_json(200, {"ok": True, **(result or {})})
        except subprocess.TimeoutExpired:
            self.close_connection = True
            self.send_json(400, {"error": "не удалось выполнить операцию"})
        except (ValueError, RuntimeError) as e:
            self.close_connection = True
            self.send_json(400, {"error": str(e)})
        except Exception as error:
            self.log_failure(error)
            self.close_connection = True
            self.send_json(500, {"error": "не удалось выполнить операцию"})

    def model_provider_request(self, path):
        from integrations.relay import MODEL_REQUEST_LIMIT, send_model_error
        self.close_connection = True
        if (not self.same_origin(required=True)
                or self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower() != 'application/json'):
            return self.send_json(403, {'error': 'Model requests require same-origin JSON'})
        instance = own_instance()
        if (not remote_models.valid_id(instance)
                or self.headers.get_all(remote_models.INSTANCE_HEADER) != [instance]):
            return self.send_json(409, {'error': 'Model provider installation changed'})
        profiles = self.headers.get_all(remote_models.PROFILE_HEADER) or []
        if len(profiles) != 1 or not remote_models.valid_id(profiles[0]):
            return self.send_json(400, {'error': 'An exact model profile is required'})
        response_headers = {remote_models.INSTANCE_HEADER: instance, remote_models.PROFILE_HEADER: profiles[0]}
        length = int(self.headers.get('Content-Length') or 0)
        if not 0 < length <= MODEL_REQUEST_LIMIT:
            return send_model_error(self, 413, 'Model request is too large or missing a body', response_headers)
        # By the saved state: who listens is proved once, on the connected socket, before the prompt is sent.
        models, profile = published_models(lambda row: local_model_service().selected(row['id']))
        if profile is None or profile['id'] != profiles[0]:
            return send_model_error(self, 503, 'The requested managed model is not active and verified', response_headers)
        try:
            body = self.read_body(length)
            payload = json.loads(body) if len(body) == length else None
        except (ValueError, OSError, RecursionError):
            payload = None
        model = models[0]['model']
        if not isinstance(payload, dict) or payload.get('model') != model:
            return send_model_error(self, 400, 'Request model does not match the managed profile', response_headers)
        if path == '/lease':
            from integrations.local_worker import WorkerError
            try:
                reserve_model(profile['id'], payload.get('action'), self.headers.get('X-DeckAway-Lease'))
            except WorkerError as error:
                return send_model_error(self, error.status, str(error), response_headers)
            return self.send_body(200, b'{"ok":true}', 'application/json', response_headers)
        return _model_relay.forward(
            self, profile, model, path, payload, self.headers,
            response_headers=response_headers,
        )

    def screen_stream(self, name):
        if not session_exists(name):
            return self.send_json(404, {"error": "session not found"})
        from integrations import screen_stream
        screen_stream.serve(self, TMUX_COMMAND, f"={PREFIX}{name}:", TMUX_PROCESS, control=not NATIVE_WINDOWS,
                           join=join_rows(opt(name, "@cc_runtime")))

    def proxy_screen_stream(self, identity, path):
        """A computer's live screen, passed through as it comes (never through the request slots)."""
        from integrations import screen_stream
        self.close_connection = True
        backend, origin, cookie = remote_decks.terminal_socket(identity, self.language())
        try:
            request = (f'GET {path} HTTP/1.1\r\nHost: {urlsplit(origin).netloc}\r\nOrigin: {origin}\r\n'
                       f'Cookie: {cookie}\r\nAccept: text/event-stream\r\nConnection: close\r\n\r\n').encode('latin-1')
            refused = screen_stream.relay(self.connection, backend, request)
        finally:
            backend.close()
        if refused:
            return self.send_json(refused[0] if 400 <= refused[0] < 600 else 502, {'error': 'screen stream unavailable'})

    def proxy_deck(self):
        match = re.match(r'^/deck/([0-9a-f]{24})(/.*)$', self.path)
        if not match:
            return self.send_json(404, {'error':'Agent Deck route not found'})
        identity, path = match.groups()
        upgrade = self.headers.get('Upgrade','').lower() == 'websocket'
        if (self.command == 'POST' or upgrade) and not self.same_origin():
            self.close_connection = True
            return self.send_json(403, {'error':'неверный источник запроса'})
        try:
            path = remote_path(path)
            if upgrade:
                if self.command != 'GET' or not path.startswith('/t/'):
                    raise ValueError('Only terminal WebSocket upgrades are supported')
                return self.proxy_remote_terminal(identity, path)
            if urlsplit(path).path in ('/api/controller_groups', '/api/vault_take', '/api/skill_take', '/api/decks_import', '/api/tunnel_connect',
                                       '/api/tunnel_invite', '/api/tunnel_forget'):
                # Values go computer to computer through the gateway itself (`vault_grant`), never to a page.
                raise ValueError('Secret values are not passed to the page')
            if self.command == 'GET' and urlsplit(path).path == '/api/screen_stream':
                return self.proxy_screen_stream(identity, path)
            if self.command == 'GET' and path.startswith('/t') and network_settings.get().get('isolate_terminals'):
                # Never render a remote terminal page on the gateway origin while isolation is on.
                return self.redirect(f'/deck/{identity}/c/{terminal_capability(identity)}{path}')
            body = None
            if self.command == 'POST':
                route = urlsplit(path).path
                # Streamed uploads are raw bytes; every other mutation must be JSON.
                expected = 'application/octet-stream' if route == '/api/upload_raw' else 'application/json'
                if self.headers.get('Content-Type','').split(';',1)[0].strip().lower() != expected:
                    return self.send_json(403, {'error':'JSON requests are required'})
                length = int(self.headers.get('Content-Length','0'))
                limit = ((MAX_FILE_BYTES+2)//3)*4+10000 if route == '/api/upload' else MAX_FILE_BYTES if route == '/api/upload_raw' else 1000000
                if not 0 <= length <= limit:
                    self.close_connection = True
                    return self.send_json(413, {'error':'Request is too large'})
                if route != '/api/upload_raw':
                    body = self.read_body(length)
            if self.command == 'POST' and urlsplit(path).path == '/api/upload_raw':
                # Relayed as it arrives: four parallel 200 MB uploads must not sit in the gateway's memory.
                status, headers, payload = remote_decks.request_stream(identity, path, self.rfile, length, self.language())
                self.body_pending = False
            else:
                # Recognising a long piece of speech on a computer without a GPU takes longer than a page answer.
                slow = {'timeout': 120} if urlsplit(path).path in ('/api/transcribe', '/api/controller_watch') else {}
                # The Questions tab asks every few seconds; a computer that went quiet answers "no" soon.
                slow = {'timeout': 8} if urlsplit(path).path == '/api/decisions' else slow
                if urlsplit(path).path == '/api/controller_file':
                    slow = {'limit': 200 * 1024 * 1024, 'timeout': 120}
                status, headers, payload = remote_decks.request(identity,self.command,path,body,self.language(),
                    content_type='application/json', compressed=path.startswith('/t'), **slow)
            ctype = next((v for k,v in headers.items() if k.lower()=='content-type'), 'application/octet-stream')
            # Remote HTML/JS under /api/* would run with the gateway origin; only JSON, and raster
            # images from the screenshot endpoint, are passed through.
            base = ctype.split(';',1)[0].strip().lower()
            if urlsplit(path).path in ('/api/image', '/api/gallery_image', '/api/controller_shot') and status == 200 and base in IMAGE_TYPES:
                return self.send_image(payload, base)
            if urlsplit(path).path == '/api/controller_file' and status == 200:
                from integrations.images import image_type
                if base in IMAGE_TYPES and image_type(payload) == base and parse_qs(urlsplit(path).query).get('download') != ['1']:
                    return self.send_image(payload, base)
                disposition = next((v for k, v in headers.items() if k.lower() == 'content-disposition'), '')
                name = unquote(disposition.partition("filename*=UTF-8''")[2])
                if not name or len(name) > 255 or any(ord(c) < 32 or c in '/\\' for c in name):
                    name = 'download'
                return self.send_download(name, payload)
            if urlsplit(path).path == '/api/download' and status == 200 and base == 'application/octet-stream':
                # The name comes from the request, not from the remote's headers.
                wanted = parse_qs(urlsplit(path).query).get('path', [''])[0]
                return self.send_download(os.path.basename(wanted.rstrip('/')) or 'download', payload)
            if path.startswith('/api/') and base != 'application/json':
                raise ValueError('Remote DeckAway returned a non-JSON API response')
            # ttyd's absolute base path must stay on the gateway, including its WebSocket URL.
            if path.startswith('/t') and 'text/html' in ctype:
                prefix = '/deck/'+identity+'/t/'
                payload = payload.replace(b'/t/', prefix.encode())
                from integrations.page_delivery import accepts_gzip
                if accepts_gzip(self.headers.get('Accept-Encoding', '')):
                    # The phone gets ttyd's page packed too: 730 KB on every terminal opened over a mobile link.
                    return self.send_body(status, gzip.compress(payload, 6), ctype,
                                          {'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding'})
            return self.send_body(status,payload,ctype)
        except (ValueError,OSError,RuntimeError) as error:
            self.close_connection = True
            # The place and type only: the access log line alone does not tell a slow computer from a dropped link.
            print(f'deck proxy {identity[:6]} {urlsplit(path).path}: {type(error).__name__}'
                  + (f': {error}' if isinstance(error, ValueError) else ''), file=sys.stderr, flush=True)
            return self.send_json(502, {'error':str(error) if isinstance(error,ValueError) else 'Remote DeckAway is unavailable'})

    def proxy_isolated_terminal(self):
        identity, token, path = ISOLATED_ROUTE.match(self.path).groups()
        upgrade = self.headers.get('Upgrade','').lower() == 'websocket'
        if (self.command != 'GET' or not network_settings.get().get('isolate_terminals')
                or identity not in {d.get('id') for d in remote_decks.status().get('decks', [])}
                or not capability_valid(identity, token)):
            self.close_connection = True
            return self.send_json(404, {'error':'Agent Deck route not found'})
        # The sandboxed page has an opaque origin ("null"); any other foreign origin is refused.
        if upgrade and self.headers.get('Origin') not in (None, 'null') and not self.same_origin():
            self.close_connection = True
            return self.send_json(403, {'error':'неверный источник запроса'})
        try:
            path = remote_path(path)
            if upgrade:
                return self.proxy_remote_terminal(identity, path)
            status, headers, payload = remote_decks.request(identity, 'GET', path, None, self.language())
            ctype = next((v for k,v in headers.items() if k.lower()=='content-type'), 'application/octet-stream')
            if 'text/html' in ctype:
                payload = payload.replace(b'/t/', f'/deck/{identity}/c/{token}/t/'.encode())
                if status == 200:
                    payload = payload.replace(b'<head>', b'<head>' + ISOLATED_TERMINAL_STYLE, 1)
            self.send_response(status)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', SANDBOX)
            self.send_header('Referrer-Policy', 'no-referrer')  # The path is the credential.
            self.send_header('Access-Control-Allow-Origin', '*')  # ttyd fetches its token from the opaque origin.
            self.end_headers()
            self.wfile.write(payload)
        except (ValueError,OSError,RuntimeError) as error:
            self.close_connection = True
            return self.send_json(502, {'error':str(error) if isinstance(error,ValueError) else 'Remote DeckAway is unavailable'})

    def controller_request(self, route, query):
        service = controller_service()
        try:
            if route == "/api/controllers":
                return self.send_json(200, service.overview())
            if route == "/api/controller_finds":
                return self.send_json(200, service.finds.view(int(query["id"][0])))
            if route == "/api/controller_offer":
                if "find" in query:
                    return self.send_json(200, service.finds.offer(int(query["id"][0]), int(query["find"][0])))
                from integrations import controller_prepare
                return self.send_json(200, controller_prepare.offer(gh, project_directory.get(), query.get("repo", [""])[0], query.get("path", [""])[0]))
            if route == "/api/controller_repos":
                from integrations import controller_prepare
                return self.send_json(200, {"repos": controller_prepare.found(project_directory.get())})
            if route == "/api/controller_waiting":
                return self.send_json(200, service.waiting(query.get("mark", [""])[0], int(query.get("after", ["0"])[0]), float(query.get("back", ["3600"])[0]),
                                                         int(query["talk"][0]) if "talk" in query else None, watch_actions=query.get("watch_actions")==["1"]))
            identity = int(query.get("id", [""])[0])
            if route == "/api/controller":
                return self.send_json(200, service.payload(identity))
            if route == "/api/controller_file":
                name, data, kind = service.attachment(service.store.one('messages', identity), int(query.get('n', ['-1'])[0]), full=True)
                if kind and query.get('download') != ['1']:
                    return self.send_image(data, kind)
                return self.send_download(name, data)
            if route == "/api/controller_log":
                return self.send_json(200, service.log(identity))
            data = (service.news_picture if route == "/api/controller_news_picture" else service.shot)(identity, int(query.get("n", ["0"])[0]))
        except ValueError as error:
            return self.send_json(400, {"error": "Запись не найдена" if str(error).startswith(("invalid literal", "could not convert")) else str(error)})
        except subprocess.TimeoutExpired:
            return self.send_json(502, {"error": "GitHub не ответил, попробуйте ещё раз"})
        except (OSError, sqlite3.Error) as error:
            return self.send_json(500, {"error": f"Не удалось прочитать контроллер: {type(error).__name__}"})
        self.send_response(200)
        for name, value in (("Content-Type", "image/png"), ("Content-Length", str(len(data))), ("Cache-Control", "private, max-age=3600"),
                            ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "sandbox")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def page_request(self, route, query):
        """page_link: the page asks its gateway; page_place and page_file: the gateway asks the file's computer."""
        try:
            if route == '/api/page_place':
                return self.send_json(200, page_place(query))
            if route == '/api/page_file':
                return self.send_page(*page_file(query.get('site', [''])[0], query.get('path', [''])[0]), '')
            deck = query.get('deck', [''])[0]
            if not deck:
                place = page_place(query)
            else:
                from integrations.gateway import get_json
                asked = urlencode({key: query.get(key, [''])[0] for key in ('name', 'path')})
                status, place = get_json(remote_decks, deck, '/api/page_place?' + asked, timeout=15)
                if status == 404:
                    raise ValueError('Обновите DeckAway на этом компьютере')
                if status != 200 or not all(isinstance(place.get(key), str) for key in ('path', 'site')):
                    raise ValueError(str(place.get('error') or 'Файл или папка недоступны'))
            return self.send_json(200, {'url': page_link(deck, place), 'path': place['path']})
        except ValueError as error:
            return self.send_json(400, {'error': str(error)})
        except (OSError, RuntimeError):
            return self.send_json(502, {'error': 'Remote DeckAway is unavailable'})

    def serve_page(self):
        match = pages.ROUTE.match(self.path)
        if not match or self.command != 'GET':
            return self.send_json(404, {'error': 'Agent Deck route not found'})
        deck, token, site, path = match.groups()
        identity = '' if deck == 'here' else deck
        if not capability_valid(f'page:{identity}:{site}', token):
            return self.send_json(404, {'error': 'Ссылка на страницу устарела. Откройте файл заново.'})
        try:
            folder, wanted = pages.unpack(site), pages.disk_path(path)
            if identity:
                status, headers, data = remote_decks.request(identity, 'GET', '/api/page_file?' + urlencode(
                    {'site': folder, 'path': wanted}), None, self.language())
                kind = next((v for k, v in headers.items() if k.lower() == 'content-type'), '').split(';', 1)[0]
                if status != 200 or kind not in pages.TYPES:
                    return self.send_json(404, {'error': 'Файл или папка недоступны'})
            else:
                kind, data = page_file(folder, wanted)
            return self.send_page(kind, data, f'/h/{deck}/{token}/{site}')
        except ValueError as error:
            return self.send_json(404, {'error': str(error)})
        except (OSError, RuntimeError):
            return self.send_json(502, {'error': 'Remote DeckAway is unavailable'})

    def send_page(self, kind, data, prefix):
        # Without a prefix (the gateway asked) the file goes as it is; opened by hand it is still sandboxed.
        ctype, body, headers = pages.ready(kind, data, prefix) if prefix else (kind, data, {'Content-Security-Policy': pages.SANDBOX})
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def proxy_remote_terminal(self, identity, path):
        backend, origin, cookie = remote_decks.terminal_socket(identity,self.language())
        try:
            lines = [f'GET {path} HTTP/1.1', 'Host: '+urlsplit(origin).netloc,
                     'Origin: '+origin, 'Cookie: '+cookie, 'Connection: Upgrade', 'Upgrade: websocket']
            for key in ('Sec-WebSocket-Key','Sec-WebSocket-Version','Sec-WebSocket-Protocol','Sec-WebSocket-Extensions'):
                value = self.headers.get(key)
                if value:lines.append(key+': '+value)
            backend.sendall(('\r\n'.join(lines)+'\r\n\r\n').encode('latin-1'))
            incoming = b''
            while b'\r\n\r\n' not in incoming:
                chunk = backend.recv(4096)
                if not chunk or len(incoming)>65536:raise ValueError('Invalid remote WebSocket handshake')
                incoming += chunk
            head, pending = incoming.split(b'\r\n\r\n',1)
            rows = head.decode('latin-1').split('\r\n')
            status = rows[0].split()
            if len(status) < 2 or status[1] != '101':raise ValueError('Remote terminal rejected the connection; reconnect the DeckAway')
            allowed = {'upgrade','connection','sec-websocket-accept','sec-websocket-protocol','sec-websocket-extensions'}
            clean = [row for row in rows[1:] if ':' in row and row.split(':',1)[0].lower() in allowed]
            self.connection.sendall(('HTTP/1.1 101 Switching Protocols\r\n'+'\r\n'.join(clean)+'\r\n\r\n').encode('latin-1')+pending)
            self.close_connection = True
            try:
                while True:
                    readable = ready_sockets([self.connection, backend], 300)
                    if not readable:break
                    for connection in readable:
                        chunk = connection.recv(65536)
                        if not chunk:return
                        (backend if connection is self.connection else self.connection).sendall(chunk)
            except OSError:
                pass  # The socket is already upgraded; an HTTP error response would corrupt the stream.
        finally:backend.close()

    def docker_tunnel(self):
        """Raw pipe into this computer's Docker for another DeckAway, only while it is marked for containers."""
        from integrations.containers import UPGRADE, pump
        self.close_connection = True
        if self.headers.get('Upgrade', '').lower() != UPGRADE or not self.same_origin(required=True):
            return self.send_json(403, {'error': 'неверный источник запроса'})
        try:
            backend = containers_service().connect()
        except (ValueError, OSError) as error:
            return self.send_json(409, {'error': str(error) if isinstance(error, ValueError) else 'Docker is not running on this computer'})
        try:
            self.connection.sendall(f'HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: {UPGRADE}\r\n\r\n'.encode())
            self.connection.settimeout(None)  # `docker logs -f` and waiting on a container stay silent for hours.
            pump(self.connection, backend)
        except OSError:
            pass  # The socket is already upgraded; an HTTP error response would corrupt the stream.
        finally:
            backend.close()

    def proxy_tty(self):
        """Raw pass-through to ttyd (HTTP + websocket upgrade)."""
        upgrade = "websocket" in self.headers.get("Upgrade", "").lower()
        # Safari sends no Origin on same-origin WebSocket handshakes; a present-but-foreign
        # Origin is still rejected here, and ttyd's own -O re-checks what it receives.
        if upgrade and not self.same_origin():
            return self.send_json(403, {"error": "неверный источник WebSocket"})
        if not terminal_query_ok(self.path):
            self.close_connection = True
            return self.send_json(400, {"error": "в ссылке на терминал может быть только имя сессии"})
        try:
            backend = open_tty_backend()
        except OSError as error:
            return self.send_json(502, {"error": f"ttyd unavailable ({type(error).__name__})"})
        lines = [f"{self.command} {self.path} HTTP/1.1"]
        for k, v in self.headers.items():
            if k.lower() in ("authorization",) or (not upgrade and k.lower() == "connection"):
                continue
            lines.append(f"{k}: {v}")
        if not upgrade:
            lines.append("Connection: close")
        return self.pipe_tty(backend, lines, upgrade)

    def near_request(self):
        """The HTTPS door of near terminals: a ping, and one session's ttyd under the path this computer signed."""
        self.close_connection = True
        if self.command not in ('GET', 'HEAD'):
            return self.send_json(405, {'error': 'method not allowed'})
        if self.path == near.PING:
            self.send_response(204)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            return self.end_headers()
        found = near.check(COOKIE_KEY, terminal_epoch(), self.path)
        if not found or not terminal_query_ok(found[3]):
            return self.send_json(404, {'error': 'Agent Deck route not found'})
        name, origin, prefix, path = found
        arg = parse_qs(urlsplit(path).query).get('arg', [''])[0]
        upgrade = 'websocket' in self.headers.get('Upgrade', '').lower()
        # The signature names one session: its page and its WebSocket may open that one only.
        if (arg or upgrade) and arg != '=cc-' + name:
            return self.send_json(404, {'error': 'Agent Deck route not found'})
        # Safari sends no Origin on a same-origin handshake; a foreign one is refused, the path is the credential.
        if upgrade and not self.same_origin():
            return self.send_json(403, {'error': 'неверный источник WebSocket'})
        try:
            backend = open_tty_backend()
        except OSError as error:
            return self.send_json(502, {'error': f'ttyd unavailable ({type(error).__name__})'})
        if upgrade:
            # ttyd's -O compares Origin with Host; it sees the panel's own pair, never the browser's name.
            keep = ('sec-websocket-key', 'sec-websocket-version', 'sec-websocket-protocol', 'sec-websocket-extensions', 'upgrade', 'connection')
            lines = [f'GET {path} HTTP/1.1', 'Host: localhost', 'Origin: http://localhost']
            lines += [f'{k}: {v}' for k, v in self.headers.items() if k.lower() in keep]
            return self.pipe_tty(backend, lines, True, frame=False)
        try:
            status, headers, payload = near.fetch(backend, path)
        except (OSError, ValueError):
            return self.send_json(502, {'error': 'ttyd unavailable'})
        finally:
            backend.close()
        ctype = headers.get('content-type', 'application/octet-stream')
        if 'text/html' in ctype:
            payload = payload.replace(b'/t/', prefix.encode() + b'/t/')
            if status == 200:
                payload = payload.replace(b'<head>', b'<head>' + ISOLATED_TERMINAL_STYLE, 1)
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')  # The path is the credential.
        self.send_header('Content-Security-Policy', f'frame-ancestors {origin}')
        from integrations.page_delivery import accepts_gzip
        if 'text/html' in ctype and accepts_gzip(self.headers.get('Accept-Encoding', '')):
            payload = gzip.compress(payload, 6)
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        if self.command == 'GET':
            self.wfile.write(payload)

    def pipe_tty(self, backend, lines, upgrade, frame=True):
        backend.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        self.close_connection = True
        client = self.connection
        socks = [client, backend]
        # ttyd's page carries no framing policy of its own; the status line arrives first.
        head = b"" if frame and not upgrade else None
        try:
            while True:
                readable = ready_sockets(socks, 300)
                if not readable:
                    break
                for s in readable:
                    data = s.recv(65536)
                    if not data:
                        if head:
                            client.sendall(head)
                        return
                    if s is backend and head is not None:
                        head += data
                        if b"\r\n" not in head:
                            continue
                        data, head = with_frame_headers(head), None
                    (backend if s is client else client).sendall(data)
        except OSError:
            pass
        finally:
            backend.close()


def ready_sockets(socks, timeout):
    """select() that also counts bytes TLS has already decrypted: the HTTPS door and a tunnel hold such sockets."""
    pending = [s for s in socks if isinstance(s, ssl.SSLSocket) and s.pending()]
    readable = select.select(socks, [], [], 0 if pending else timeout)[0]
    return readable + [s for s in pending if s not in readable]


def open_tty_backend():
    """A fresh connection to ttyd: its unix socket, or the private TLS loopback on native Windows."""
    if NATIVE_WINDOWS:
        if native_terminal is None:
            raise OSError("native terminal was not started")
        return native_terminal()
    backend = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        backend.connect(TTYD_SOCK)
    except OSError:
        backend.close()
        raise
    return backend


# The panel frames its own terminals; any other page (another port on this host counts as
# same-site) could hide a terminal in an invisible frame and catch the keystrokes.
FRAME_HEADERS = (("X-Frame-Options", "SAMEORIGIN"), ("Content-Security-Policy", "frame-ancestors 'self'"))


def with_frame_headers(head):
    """Adds FRAME_HEADERS after the status line of a raw HTTP response head."""
    line, sep, rest = head.partition(b"\r\n")
    extra = b"".join(f"{name}: {value}\r\n".encode() for name, value in FRAME_HEADERS)
    return line + sep + extra + rest if sep else head


PAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")


# ---- persistence: survive tmux/server restarts -------------------------------------------
STATE_FILE = os.path.expanduser("~/.config/cc-panel/sessions.json")
_native_state_loaded = False
state_lock = threading.Lock()


def tmux_server_pid():
    out = tmux("list-sessions", "-F", "#{pid}", check=False).split()
    return out[0] if out else None


def live_sessions():
    fmt = ("#{session_name}\t#{pane_current_path}\t#{pane_current_command}\t#{@cc_sid}\t#{@cc_skip}\t"
           "#{session_created}\t#{@cc_agent}\t#{@cc_source}\t#{@cc_title}\t#{@cc_containers}\t#{@cc_runtime}\t#{@cc_auto_title}\t#{@cc_quiet}\t#{@cc_slept}")
    live = {}
    for line in tmux("list-sessions", "-F", fmt, check=False).splitlines():
        sname, path, cmd, sid, skip, created, agent, raw_source, title, containers, runtime, auto, quiet, slept = (line.split("\t") + [""] * 14)[:14]
        agent = agent or "claude"
        try:
            source = json.loads(raw_source or "null")
        except ValueError:
            source = {"kind":"invalid"}
        if sname.startswith(PREFIX):
            live[sname[len(PREFIX):]] = {"path": path, "sid": sid or None, "skip": skip == "1", "agent": agent,
                                         "running": is_running(agent, cmd, runtime) if agent != "shell" else False,
                                         "created": int(created or 0), "source": source,
                                         **({"title": title} if owner_title(sname[len(PREFIX):], title) else {}),
                                         **({"auto_title": auto} if auto else {}),
                                         **({"quiet": int(quiet)} if quiet.isdigit() else {}),
                                         **({"slept": int(slept)} if slept.isdigit() else {}),
                                         **({"containers": containers} if containers else {}),
                                         **({"runtime": runtime} if runtime else {})}
    return live


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    private_files.write_json(STATE_FILE, state, ensure_ascii=False, indent=1)
    try:
        os.unlink(STATE_FILE + ".tmp")  # Versions before 1.55 wrote through this fixed name; one may be left.
    except FileNotFoundError:
        pass


def transcript_exists(sid):
    if not valid_sid(sid):
        return False
    root = os.path.expanduser("~/.claude/projects")
    return bool(sid) and any(os.path.exists(os.path.join(root, d, f"{sid}.jsonl"))
                             for d in os.listdir(root)) if os.path.isdir(root) else False


def valid_sid(sid):
    try:
        return str(uuid.UUID(sid)) == sid
    except (ValueError, TypeError, AttributeError):
        return False


def restore_session(name, info):
    path = info.get("path") or ""
    if not os.path.isdir(path):
        print(f"restore {name}: path {path!r} is gone, skipped", flush=True)
        return
    sid, skip, agent = info.get("sid"), bool(info.get("skip")), info.get("agent") or "claude"
    source, choice = info.get("source"), info.get("containers") if isinstance(info.get("containers"), str) else None
    if info.get("runtime") == "windows":
        windows_service().status()  # The Windows home folder, where this agent's conversation is found.
        return restore_windows_session(name, path, info)
    try:
        if source is not None and (not isinstance(source, dict) or source.get("kind") not in SOURCE_KINDS):
            raise ValueError("Invalid saved model source")
        # The agent comes back with the Docker it had: the session's own choice, else this computer's default.
        resume = with_containers(agent_cmd(agent, sid, True, skip, source=source), choice) if info.get("running") else None
    except ModelNotReady:
        raise  # Keep the saved conversation pending for the next state sync.
    except (ValueError, KeyError) as error:  # KeyError: an agent this version does not know.
        print(f"restore {name}: {error}; shell only", flush=True)
        resume = None
    if source is None:
        create_session(name, path, agent, skip, sid, resume)
    else:
        create_session(name, path, agent, skip, sid, resume, source)
    restore_titles(name, info)
    if choice:
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_containers', choice, check=False)
    if resume:
        note_containers(name, choice)
    print(f"restored {name} ({agent}{', resumed' if resume else ', shell only'})", flush=True)


def restore_titles(name, info):
    for key, option in (('title', '@cc_title'), ('auto_title', '@cc_auto_title')):
        if isinstance(value := info.get(key), str) and owner_title(name, value):
            tmux('set-option', '-t', f'={PREFIX}{name}:', option, value)
    if isinstance(quiet := info.get('quiet'), int) and quiet > 0:
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_quiet', str(quiet), check=False)
    if isinstance(slept := info.get('slept'), int) and slept > 0 and not info.get('running'):
        tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_slept', str(slept), check=False)


def restore_windows_session(name, path, info):
    sid, skip, agent = info.get("sid"), bool(info.get("skip")), info.get("agent") or "claude"
    source = info.get('source')
    try:
        resume = windows_agent_cmd(agent, path, sid, agent != "shell", skip, source) if info.get("running") or agent == "shell" else None
    except ModelNotReady:
        raise  # Keep the saved conversation pending for the next state sync.
    except (ValueError, KeyError) as error:
        print(f"restore {name}: {error}; shell only", flush=True)
        resume = None
    if source is None:
        create_session(name, path, agent, skip, sid, resume)
    else:
        create_session(name, path, agent, skip, sid, resume, source)
    tmux('set-option', '-t', f'={PREFIX}{name}:', '@cc_runtime', 'windows')
    restore_titles(name, info)
    print(f"restored {name} ({agent}{', resumed' if resume else ', shell only'})", flush=True)


def containers_ready():
    """Sockets to the computers marked for containers exist before agents come back and look for their Docker."""
    try:
        containers_service().refresh()
    except Exception as error:  # Restoring sessions matters more than where their containers run.
        print(f"containers before restore: {type(error).__name__}", flush=True)


def sync_state():
    """Save live sessions; if the tmux server changed (reboot/crash), recreate the saved ones."""
    global _native_state_loaded
    with state_lock:
        # psmux keeps one server per session. Reconcile saved sessions once at panel startup,
        # then save the live set even when the last session is closed.
        pid = "windows-native" if NATIVE_WINDOWS else tmux_server_pid()
        if not pid:
            return
        state = load_state()
        pending = {}
        if (NATIVE_WINDOWS and not _native_state_loaded) or (state.get("server_pid") and state["server_pid"] != pid):
            pending = dict(state.get("sessions") or {})
        else:
            pending = {name: state["sessions"][name] for name in state.get("pending_restore", [])
                       if name in (state.get("sessions") or {})}
        failed = {}
        if pending:
            live = live_sessions()
            if not NATIVE_WINDOWS and any(name not in live for name in pending):
                containers_ready()
            for name, info in pending.items():
                if name not in live:
                    try:
                        restore_session(name, info)
                    except ModelNotReady:
                        failed[name] = info
                    except Exception as e:  # One session must not keep the others from coming back.
                        failed[name] = info
                        print(f"restore {name} failed: {type(e).__name__}", flush=True)
        live = live_sessions()
        failed = {name: info for name, info in failed.items() if name not in live}
        new = {"server_pid": pid, "sessions": {**failed, **live}}
        if failed:
            # Only failed restores survive disappearance; intentionally closed live sessions stay closed.
            new["pending_restore"] = sorted(failed)
        for info in new["sessions"].values():
            info.pop("created", None)
        if new != state:
            save_state(new)
        _native_state_loaded = True


def sync_loop():
    cleanup_at = 0
    while True:
        try:
            sync_state()
            if time.time() >= cleanup_at:
                cleanup_uploads()
                cleanup_at = time.time() + 60
        except Exception as e:  # keep the loop alive whatever happens
            print(f"sync error: {e}", flush=True)
        time.sleep(5)


# systemd stops a whole unit when the kernel kills one of its processes for memory: one heavy agent
# (or its tests) running out of RAM would end its tmux session, shell and all, and the tab vanishes.
# With "continue" only the killed process ends; the session stays and the agent can be resumed.
OOM_DROP_INS = (("tmux-spawn-.scope.d", "Scope"), ("cc-tmux.service.d", "Service"))


def keep_sessions_on_oom(home=None, run=subprocess.run):
    if sys.platform != "linux" or not os.path.isdir(f"/run/user/{os.getuid()}/systemd"):
        return  # No systemd user manager here (Docker, macOS).
    units, changed = os.path.join(home or os.path.expanduser("~"), ".config", "systemd", "user"), False
    for folder, section in OOM_DROP_INS:
        path = os.path.join(units, folder, "agent-deck-oom.conf")
        text = f"# Written by DeckAway: out of memory ends one process, not the tmux session.\n[{section}]\nOOMPolicy=continue\n"
        try:
            with open(path) as stream:
                if stream.read() == text:
                    continue
        except OSError:
            pass
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w") as stream:
                stream.write(text)
            os.replace(path + ".tmp", path)
            changed = True
        except OSError as error:
            print(f"Could not keep sessions alive on low memory: {error}", flush=True)
    if changed:
        try:
            run(["systemctl", "--user", "daemon-reload"], input=b"", capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            print("Could not reload systemd user units", flush=True)


def project_folders(root):
    """Folders in the projects directory with when they were last worked in, for a list sorted by that.
    A folder's own time changes only when an entry is added or removed; git's index changes with every commit
    or staged file, so the later of both is taken."""
    folders = []
    for entry in os.scandir(root):
        if not entry.is_dir() or entry.name.startswith(".") or entry.name.endswith(".worktrees"):
            continue
        try:
            changed = entry.stat().st_mtime
            index = os.path.join(entry.path, ".git", "index")
            if os.path.isfile(index):
                changed = max(changed, os.stat(index).st_mtime)
        except OSError:
            continue
        folders.append({"name": entry.name, "changed": int(changed)})
    return sorted(folders, key=lambda f: -f["changed"])


def windows_project_folders():
    """Folders in the Windows projects directory (C:\\Users\\<user>\\dev by default) plus recent Windows
    session folders on any Windows drive, sorted by last work."""
    from integrations.windows import to_windows
    service = windows_service()
    saved = project_directory.get_windows()
    linux_root, win_root = service.projects_dir(saved=saved, create=True)
    if not linux_root or not win_root:
        return [], ""
    status = service.status(saved_projects=saved)
    win_home = status.get("windows_home") or ""
    by_key = {}
    if os.path.isdir(linux_root):
        for item in project_folders(linux_root):
            win_path = to_windows(os.path.join(linux_root, item["name"]))
            if not win_path:
                continue
            by_key[win_path.rstrip("\\").lower()] = {**item, "path": win_path}
    recent = []
    try:
        for s in list_sessions():
            if s.get("runtime") == "windows" and s.get("path"):
                recent.append((s["path"], int(s.get("activity") or s.get("created") or 0)))
    except Exception:
        pass
    try:
        for info in (load_state().get("sessions") or {}).values():
            if isinstance(info, dict) and info.get("runtime") == "windows" and info.get("path"):
                recent.append((info["path"], int(info.get("saved") or info.get("created") or 0)))
    except Exception:
        pass
    skip_keys = {win_home.rstrip("\\").lower(), win_root.rstrip("\\").lower()}
    for raw_path, stamp in recent:
        if not isinstance(raw_path, str) or os.path.islink(raw_path) or not os.path.isdir(raw_path):
            continue
        win_path = to_windows(raw_path)
        if not win_path:
            continue
        key = win_path.rstrip("\\").lower()
        if key in skip_keys:
            continue
        try:
            mtime = int(os.stat(raw_path).st_mtime)
        except OSError:
            mtime = 0
        changed = max(stamp, mtime)
        if key in by_key:
            by_key[key]["changed"] = max(by_key[key]["changed"], changed)
        else:
            name = os.path.basename(raw_path.rstrip("/")) or win_path
            by_key[key] = {"name": name, "changed": changed, "path": win_path, "outside": True}
    return sorted(by_key.values(), key=lambda f: (-f["changed"], f["name"].lower())), win_root


def enable_terminal_links():
    """Agents' links (OSC 8) reach the browser terminal only when tmux knows it takes them. An in-panel
    update does not rewrite ~/.tmux.conf, so the running server is told once, for clients attached from now."""
    try:
        if "hyperlinks" not in tmux("show-options", "-s", "terminal-features", check=False):
            tmux("set-option", "-as", "terminal-features", ",xterm*:hyperlinks", check=False)
    except (OSError, subprocess.TimeoutExpired):
        print("Could not turn on terminal links in tmux", flush=True)


def main(on_ready=None):
    keep_sessions_on_oom()
    if sys.platform == "darwin" and os.environ.get("TMUX_SOCKET_NAME") and not tmux_server_pid():
        config = os.path.expanduser("~/.config/cc-panel/tmux.conf")
        tmux("-f", config, "new-session", "-d", "-s", "_keep")
    if not NATIVE_WINDOWS:
        enable_terminal_links()
    if LMStudio:
        try:
            model_service()
            _model_relay.start()
            references = {source.get("binding") for info in list(load_state().get("sessions", {}).values()) + list(live_sessions().values()) if isinstance(source := info.get("source"), dict) and source.get("kind") == "lmstudio"}
            _model_relay.bindings.prune(references)
        except (OSError, ValueError):
            print('Local model relay could not be started', flush=True)
    threading.Thread(target=restore_local_model, name='deckaway-local-model', daemon=True).start()
    auto_update_service().run()
    threading.Thread(target=sync_loop, daemon=True).start()
    threading.Thread(target=backup_loop, name='agent-deck-backups', daemon=True).start()
    threading.Thread(target=spread_network_loop, name='deckaway-share-network-loop', daemon=True).start()
    if tunnel_links.links():
        tunnel_links.start()
    threading.Thread(target=feature_groups().run_forever, name='agent-deck-feature-groups', daemon=True).start()
    threading.Thread(target=gallery_loop, name='agent-deck-gallery', daemon=True).start()
    try:
        from integrations import dependencies
        dependencies.ensure()  # Downloads pinned cryptography in the background when missing.
    except (ImportError, OSError, ValueError) as error:
        print(f'Notification components could not be checked: {error}', flush=True)
    try:
        from integrations import skills
        placed = skills.install()  # DeckAway's skills into each agent's own folder (integrations/skills.py).
        if 'foreign' in placed.values():
            print('Skills: a folder of the same name is the owner\'s own and was left as it is', flush=True)
    except (ImportError, OSError, ValueError) as error:
        print(f'Skills could not be installed: {type(error).__name__}', flush=True)
    from integrations.windows import in_wsl
    if in_wsl():
        threading.Thread(target=install_windows_skills, name='deckaway-windows-skills', daemon=True).start()
    # Each on its own: one that cannot start must not keep the others from starting.
    for what, service in (('Notifications', push_service),          # Idles until a device subscribes.
                          ('Scheduled prompts', schedule_service),
                          ('Agent upkeep', upkeep_service),
                          ('Token count', spend_service),
                          ('Controllers', controller_service),
                          ('Containers', containers_service)):    # Sockets and Docker contexts.
        try:
            service().start()
        except (ImportError, OSError, ValueError) as error:
            print(f'{what} could not start: {error}', flush=True)
    try:
        redeliver_decisions()
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f'decisions: {type(error).__name__}', flush=True)
    if Telegram:
        try:
            telegram_service().start()
        except (OSError, ValueError):
            print('Telegram integration settings could not be loaded', flush=True)
    lan_listener.start()  # A second door on the local network, only while its switch is on.
    near_listener.start()  # Terminals over this computer's own Tailscale HTTPS name, only while switched on.
    start_loopback()
    httpd = PanelHTTPServer((BIND_HOST, BIND_PORT), Handler)
    httpd.daemon_threads = True
    print(f"cc-panel on http://{BIND_HOST}:{BIND_PORT}", flush=True)
    if on_ready is not None:
        on_ready()
    httpd.serve_forever()


if __name__ == "__main__":
    main()
