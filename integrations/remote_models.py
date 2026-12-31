"""Publish active managed models and select a model on a paired DeckAway."""
from concurrent.futures import ThreadPoolExecutor
import json

from .relay import IDENTITY, MODEL_PATHS, paired_model_descriptor


INSTANCE_HEADER = 'X-DeckAway-Instance'
PROFILE_HEADER = 'X-DeckAway-Model-Profile'
PROVIDER_ROUTES = {route: path for path, route in MODEL_PATHS.items()}
PROVIDER_ROUTES['/api/model_lease'] = '/lease'
COMPLETION_LIMIT = 4 * 1024 * 1024
UNAVAILABLE = 'The paired model is unavailable; check Local models on its computer'


def valid_id(value):
    return isinstance(value, str) and IDENTITY.fullmatch(value) is not None


def printable(value, limit=240):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and value == value.strip()


def model_row(profile, model, name, context):
    """Allow only catalog metadata out of the profile or into the UI."""
    if not valid_id(profile) or not printable(model) or not printable(name):
        raise ValueError('Invalid managed model metadata')
    if type(context) is not int or not 4 <= context <= 10_000_000:
        raise ValueError('Invalid managed model context length')
    return {'profile': profile, 'model': model, 'name': name,
            'context_length': context, 'tool_tested': True}


def active_models(profiles, state, available):
    """Select the release that owns the current endpoint and passed the tool probe."""
    active = next((release for release in state.get('releases', [])
                   if release['id'] == state.get('active')), None)
    if not active or not valid_id(active.get('profile_id')):
        return [], None
    profile = profiles.get(active['profile_id'])
    if (profile.get('managed_release') != active['id'] or profile.get('paired_model')
            or profile.get('url') != active.get('url') or not profile.get('key')):
        return [], None
    models = [item for item in profile.get('models', [])
              if item.get('id') == active['model'] and item.get('tool_tested') is True]
    if len(models) != 1 or not available(profile):
        return [], None
    model = models[0]
    return [model_row(profile['id'], model['id'], profile['name'], model.get('context_length'))], profile


def selection(data):
    descriptor = paired_model_descriptor(data)
    if not printable(descriptor['model']):
        raise ValueError('Invalid paired model selection')
    return descriptor


def peer_catalog(decks, deck):
    answer = decks.model_catalog(deck)
    if not isinstance(answer, dict) or not valid_id(answer.get('instance')):
        raise ValueError('The paired computer returned an invalid catalog')
    models = answer.get('models')
    if not isinstance(models, list) or len(models) > 64:
        raise ValueError('The paired computer returned an invalid catalog')
    rows = []
    for item in models:
        if not isinstance(item, dict) or item.get('tool_tested') is not True:
            raise ValueError('The paired computer returned unverified models')
        rows.append(model_row(item.get('profile'), item.get('model'), item.get('name'), item.get('context_length')))
        if answer.get('leases') is True:
            rows[-1].update(leases=True, busy=item.get('busy') is True)
    return answer['instance'], rows


def catalog_listing(decks, identities=None):
    known = [peer for peer in decks.status()['decks'] if identities is None or peer['id'] in identities]
    if not known:
        return {'computers': []}

    def read(peer):
        computer = {'deck': peer['id'], 'instance': peer.get('instance', ''), 'name': peer['name'], 'models': []}
        try:
            instance, rows = peer_catalog(decks, peer['id'])
        except (ValueError, OSError) as error:
            status = {404: 'unsupported', 412: 'unpaired'}.get(getattr(error, 'status', None), 'offline')
            return {**computer, 'status': status}
        return {**computer, 'instance': instance, 'models': rows, 'status': 'online' if rows else 'stopped'}

    with ThreadPoolExecutor(max_workers=min(8, len(known)), thread_name_prefix='model-catalog') as pool:
        return {'computers': list(pool.map(read, known))}


def catalog_match(instance, rows, descriptor):
    if instance == descriptor.get('instance'):
        return next((model for model in rows if model['profile'] == descriptor.get('profile')
                     and model['model'] == descriptor.get('model')), None)
    return None


def selected_model(decks, descriptor):
    try:
        instance, rows = peer_catalog(decks, descriptor['deck'])
        if row := catalog_match(instance, rows, descriptor):
            return row
    except (ValueError, OSError):
        pass
    raise ValueError(UNAVAILABLE)


def complete(decks, descriptor, prompt, timeout):
    """Use the exact Anthropic provider for paired profiles in background consumers too."""
    payload = {'model': descriptor['model'], 'max_tokens': 8192, 'temperature': 0.2,
               'messages': [{'role': 'user', 'content': prompt}]}
    with decks.open_model(descriptor, '/v1/messages', payload, {'anthropic-version': '2023-06-01'},
                          timeout=timeout) as response:
        if response.status != 200:
            raise ValueError(UNAVAILABLE)
        raw = response.read(COMPLETION_LIMIT + 1)
    if len(raw) > COMPLETION_LIMIT:
        raise ValueError('The paired model reply is too large')
    answer = json.loads(raw)
    blocks = answer.get('content') if isinstance(answer, dict) else None
    if not isinstance(blocks, list):
        raise ValueError('The paired model returned an invalid answer')
    return ''.join(block['text'] for block in blocks if isinstance(block, dict)
                   and block.get('type') == 'text' and isinstance(block.get('text'), str))
