"""One network from any entry: with `share_network` on, a gateway gives every connected computer the connections
to all the others and to itself, so the panel of any of them shows the whole network without adding each again.

What travels is what that computer needs to sign in (address, login, password), from the gateway to a computer it
has already signed in to, over Tailscale; the receiver connects each one through `RemoteDecks.save`, which signs
in, checks it is a DeckAway and pairs, exactly as when the owner types it. Only Tailscale addresses are given
(a pair key, made by the receiver itself, is what trusts any other address). A computer the receiver already
knows (same installation id or address) is left as it is; nothing is ever removed this way.
"""
from urllib.parse import urlsplit

from .lan import is_tailnet

MAX_ENTRIES = 32


def own_entry(name, host, port, username, password, instance):
    """This panel as another computer would connect to it, or None when it has no Tailscale address."""
    if not is_tailnet(host) or not password:
        return None
    return {'name': name, 'url': f'http://{host}:{port}', 'username': username, 'password': password,
            'instance': instance}


def entries(profiles, own):
    """Every connection this gateway signs in with, its own first; LAN addresses stay with the pair keys."""
    found = [own] if own else []
    for profile in profiles.values():
        if is_tailnet(urlsplit(profile.get('url', '')).hostname or '') and profile.get('password'):
            found.append({key: profile.get(key, '') for key in ('id', 'name', 'url', 'username', 'password', 'instance')})
    return found


def for_deck(all_entries, deck_id, deck_instance):
    """What one computer gets: everyone except itself, without the gateway's own ids for them."""
    return [{key: value for key, value in entry.items() if key != 'id'} for entry in all_entries
            if entry.get('id') != deck_id and not (deck_instance and entry.get('instance') == deck_instance)]


def accept(decks, offered, own_instance, own_url):
    """Connect the computers this panel does not know yet; report each by name."""
    if not isinstance(offered, list) or len(offered) > MAX_ENTRIES:
        raise ValueError('decks: a list of connections')
    with decks.lock:
        known = [(p.get('instance'), p.get('url')) for p in decks.profiles.values()]
    report = {'added': [], 'known': [], 'failed': {}}
    for entry in offered:
        if not isinstance(entry, dict):
            continue
        name, url, instance = str(entry.get('name', ''))[:100], entry.get('url'), entry.get('instance') or ''
        if (instance and instance == own_instance) or url == own_url or any(
                (instance and instance == i) or url == u for i, u in known):
            report['known'].append(name)
            continue
        if not isinstance(url, str) or not is_tailnet(urlsplit(url).hostname or ''):
            report['failed'][name] = 'not a Tailscale address'
            continue
        try:
            saved = decks.save({'name': name, 'url': url, 'username': entry.get('username', ''),
                                'password': entry.get('password', '')})
            report['added'].append(saved['name'])
            known.append((instance, url))
        except (ValueError, OSError) as error:
            report['failed'][name] = str(error)[:200]
    return report
