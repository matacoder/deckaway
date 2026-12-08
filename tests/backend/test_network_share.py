import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from integrations import network_share
from integrations.decks import RemoteDecks
from support import PanelCase
from test_lan import PASSWORD, FakeDeck, Network

MAC, RED, UK = 'http://100.68.39.62:8790', 'http://100.82.207.102:8790', 'http://100.109.113.79:8790'


class EntriesTests(unittest.TestCase):
    def test_a_computer_gets_everyone_but_itself_and_only_tailscale_addresses(self):
        own = network_share.own_entry('UK', '100.109.113.79', 8790, 'dev', 'pw', 'c' * 24)
        profiles = {'m': {'id': 'm', 'name': 'Mac', 'url': MAC, 'username': 'denis', 'password': 'p1', 'instance': 'b' * 24},
                    'r': {'id': 'r', 'name': 'RED', 'url': RED, 'username': 'red', 'password': 'p2', 'instance': 'd' * 24},
                    'l': {'id': 'l', 'name': 'LAN', 'url': 'http://192.168.1.5:8790', 'username': 'x', 'password': 'p3'}}
        everyone = network_share.entries(profiles, own)
        self.assertEqual([e['name'] for e in everyone], ['UK', 'Mac', 'RED'])
        offer = network_share.for_deck(everyone, 'm', 'b' * 24)
        self.assertEqual([(e['name'], e['url']) for e in offer], [('UK', UK), ('RED', RED)])
        self.assertNotIn('id', offer[1])
        self.assertIsNone(network_share.own_entry('UK', '127.0.0.1', 8790, 'dev', 'pw', ''))


class AcceptTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.net = Network()
        self.enterContext(patch('integrations.deck_transport.http_request', self.net))
        self.net.hosts[RED] = FakeDeck(self.home, instance='d' * 24)
        self.net.hosts[UK] = FakeDeck(self.home, instance='c' * 24)
        self.decks = RemoteDecks(self.home / 'decks', MAC, lambda: 'b' * 24, lambda: None)

    def test_unknown_computers_are_connected_known_ones_and_itself_are_left(self):
        offer = [{'name': 'UK', 'url': UK, 'username': 'dev', 'password': PASSWORD, 'instance': 'c' * 24},
                 {'name': 'RED', 'url': RED, 'username': 'red', 'password': PASSWORD, 'instance': 'd' * 24},
                 {'name': 'Me', 'url': MAC, 'username': 'denis', 'password': PASSWORD, 'instance': 'b' * 24},
                 {'name': 'LAN', 'url': 'http://192.168.1.5:8790', 'username': 'x', 'password': PASSWORD}]
        report = network_share.accept(self.decks, offer, 'b' * 24, MAC)
        self.assertEqual(report['added'], ['UK', 'RED'])
        self.assertEqual(report['known'], ['Me'])
        self.assertEqual(list(report['failed']), ['LAN'])
        self.assertEqual(sorted(p['name'] for p in self.decks.status()['decks']), ['RED', 'UK'])
        again = network_share.accept(self.decks, offer[:2], 'b' * 24, MAC)
        self.assertEqual((again['added'], again['known']), ([], ['UK', 'RED']))
        with self.assertRaises(ValueError):
            network_share.accept(self.decks, 'x', 'b' * 24, MAC)


class SpreadTests(PanelCase):
    def test_the_gateway_offers_each_computer_the_others_only_when_switched_on(self):
        sent = []

        def request(identity, method, path, body, timeout=20):
            sent.append((identity, path, json.loads(body)))
            return 200, {}, b'{"added": [], "known": [], "failed": {}}'
        profiles = {'m' * 24: {'id': 'm' * 24, 'name': 'Mac', 'url': MAC, 'username': 'denis', 'password': 'p1',
                               'instance': 'b' * 24},
                    'r' * 24: {'id': 'r' * 24, 'name': 'RED', 'url': RED, 'username': 'red', 'password': 'p2'}}
        import threading
        self.panel.remote_decks = SimpleNamespace(request=request, profiles=profiles, lock=threading.RLock())
        self.assertEqual(self.panel.spread_network(), {})
        self.assertEqual(sent, [])
        self.panel.network_settings.save({'name': 'UK', 'share_network': True})
        with patch.object(self.panel, 'BIND_HOST', '100.109.113.79'):
            report = self.panel.spread_network()
        self.assertEqual(set(report), {'Mac', 'RED'})
        to_mac = next(body['decks'] for identity, _, body in sent if identity == 'm' * 24)
        self.assertEqual([e['name'] for e in to_mac], ['UK', 'RED'])
        self.assertEqual(to_mac[0]['url'], UK)
        self.assertTrue(all(path == '/api/decks_import' for _, path, _ in sent))


if __name__ == '__main__':
    unittest.main()
