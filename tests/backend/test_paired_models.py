import http.client
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, call, patch

from integrations.decks import RemoteDecks
from integrations.deck_transport import Unreachable
from integrations.lmstudio import LMStudio
from integrations.relay import LoopbackHTTPServer, PairedModelError, Relay, read_json


DESCRIPTOR = {'deck': 'a' * 24, 'instance': 'b' * 24, 'profile': 'c' * 24, 'model': 'qwen/qwen3.8-27b'}
URL = 'http://100.64.0.20:8790'
ALTERNATE = 'http://192.168.2.10:8790'
PAIR = {'id': 'd' * 16, 'key': 'e' * 64}


class PairedModelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.decks = RemoteDecks(self.directory / 'discovery', 'http://100.64.0.10:8790', local_address=lambda: None)
        self.decks.profiles[DESCRIPTOR['deck']] = {
            'id': DESCRIPTOR['deck'], 'name': 'RED', 'url': URL, 'username': 'user',
            'password': 'do-not-send-a-password', 'instance': DESCRIPTOR['instance'], 'pair': PAIR,
        }
        proof = patch.object(self.decks, 'prove', return_value='cc_auth=panel-cookie')
        login = patch.object(self.decks, 'login')
        self.proof, self.login = proof.start(), login.start()
        self.addCleanup(proof.stop)
        self.addCleanup(login.stop)

    def metadata(self, **extra):
        return {'name': 'RED model', 'paired_model': DESCRIPTOR, 'models': [{
            'id': DESCRIPTOR['model'], 'context_length': 131072, 'tool_tested': True,
        }], **extra}

    def record_profile(self):
        profiles = LMStudio(self.directory / 'profiles')
        identity = profiles.register_paired(self.metadata())
        return profiles, profiles.get(identity)

    def test_paired_registration_is_immutable_secret_free_and_does_not_replace_manual(self):
        profiles = LMStudio(self.directory / 'profiles')
        manual = profiles.save({'url': 'http://100.64.0.20:1234', 'name': 'RED model', 'key': 'manual-key'})
        new = profiles.register_paired(self.metadata(key='ignored', url='http://localhost:1234'))
        self.assertEqual(new, profiles.register_paired(self.metadata()))
        p = profiles.get(new)
        self.assertNotEqual(manual['id'], new)
        self.assertEqual(profiles.get(manual['id'])['url'], 'http://100.64.0.20:1234')
        self.assertEqual(p['paired_model'], DESCRIPTOR)
        self.assertEqual(p['url'], '')
        self.assertNotIn('key', p)
        self.assertEqual(p['models'][0]['context_length'], 131072)
        with patch('integrations.lmstudio.request') as direct:
            for action in (profiles.test, profiles.benchmark):
                with self.assertRaisesRegex(ValueError, 'owns this model'):
                    action({'id': new, 'model': DESCRIPTOR['model']})
            with self.assertRaisesRegex(ValueError, 'connected DeckAway'):
                profiles.probe(new)
            with self.assertRaises(ValueError):
                profiles.save({'name': 'fake', 'url': 'http://test', 'paired_model': DESCRIPTOR})
            with self.assertRaises(ValueError):
                profiles.save({'id': new, 'name': 'fake', 'url': 'http://test'})
            direct.assert_not_called()

    def test_relay_streams_before_eof_and_never_supplies_local_secrets_to_provider(self):
        provider_requests = []
        finish = threading.Event()
        first = b'data: {"type":"content_block_delta","delta":{"text":"hello"}}\n\n'

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                provider_requests.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('X-DeckAway-Instance', DESCRIPTOR['instance'])
                self.send_header('X-DeckAway-Model-Profile', DESCRIPTOR['profile'])
                self.end_headers()
                self.wfile.write(first)
                self.wfile.flush()
                finish.wait(4)
                self.wfile.write(b'data: {"type":"message_stop"}\n\n')

        upstream = LoopbackHTTPServer(('127.0.0.1', 0), Provider)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        self.addCleanup(upstream.server_close)
        self.addCleanup(upstream.shutdown)
        self.addCleanup(finish.set)

        profiles, p = self.record_profile()
        relay = Relay(self.directory / 'profiles', profiles, open_remote=self.decks.open_model)
        relay.start()
        self.addCleanup(relay.close)
        binding = relay.bindings.create(p, DESCRIPTOR['model'])
        config = read_json(relay.config, {})
        actual = http.client.HTTPConnection
        slot = threading.BoundedSemaphore(1)
        client = actual('127.0.0.1', config['port'], timeout=2)
        self.addCleanup(client.close)
        with patch.object(self.decks, 'slot', return_value=slot), patch(
            'integrations.decks.http.client.HTTPConnection', side_effect=lambda *args, **kwargs:
            actual('127.0.0.1', upstream.server_port, timeout=2),
        ) as dial:
            client.request('POST', '/providers/' + binding + '/v1/messages',
                           json.dumps({'model': DESCRIPTOR['model'], 'stream': True, 'output_config': {'effort': 'high'}}),
                           {'Authorization': 'Bearer ' + config['token'], 'x-api-key': 'secret',
                            'Cookie': 'untrusted', 'anthropic-version': '2023-06-01'})
            response = client.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(len(first)), first)
            self.assertFalse(slot.acquire(blocking=False))
            finish.set()
            self.assertIn(b'message_stop', response.read())
            dial.assert_called_once_with('100.64.0.20', 8790, timeout=4)
        self.login.assert_not_called()
        self.proof.assert_called_once_with(URL, PAIR, True)
        route, headers, payload = provider_requests[0]
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(route, '/api/model_messages')
        self.assertEqual(headers['cookie'], 'cc_auth=panel-cookie')
        self.assertEqual(headers['origin'], URL)
        self.assertEqual(headers['x-deckaway-instance'], DESCRIPTOR['instance'])
        self.assertEqual(headers['x-deckaway-model-profile'], DESCRIPTOR['profile'])
        self.assertEqual(headers['anthropic-version'], '2023-06-01')
        self.assertNotIn('authorization', headers)
        self.assertNotIn('x-api-key', headers)
        self.assertEqual(payload['output_config']['effort'], 'xhigh')
        self.assertTrue(slot.acquire(timeout=1))
        slot.release()
        self.assertEqual(relay.bindings.get(binding)['paired_model'], DESCRIPTOR)
        changed = dict(p, paired_model={**DESCRIPTOR, 'profile': 'f' * 24})
        self.assertFalse(relay.bindings.matches(relay.bindings.get(binding), changed))

    def test_unauthorized_disconnect_redirect_and_changed_identity_are_never_replayed(self):
        for returned, expected in ((401, 503), (302, 502), (200, 409), (http.client.RemoteDisconnected, 502)):
            with self.subTest(returned=returned):
                self.decks.cookies.clear()
                self.decks.proven.clear()
                with patch('integrations.decks.http.client.HTTPConnection') as dial:
                    connection = dial.return_value
                    response = connection.getresponse.return_value
                    if isinstance(returned, int):
                        response.status = returned
                        response.getheader.return_value = 'wrong-identity'
                    else:
                        connection.getresponse.side_effect = returned
                    with self.assertRaises(PairedModelError) as error, self.decks.open_model(
                        DESCRIPTOR, '/v1/messages/count_tokens', {'model': DESCRIPTOR['model']}
                    ):
                        self.fail('An unsafe provider response was exposed')
                    self.assertEqual(error.exception.status, expected)
                    if returned == 401:
                        self.assertIn('sign-in expired', str(error.exception))
                        self.assertNotIn(DESCRIPTOR['deck'], self.decks.cookies)
                    dial.assert_called_once()
                    connection.request.assert_called_once()
                    self.assertEqual(connection.request.call_args.args[1], '/api/model_count_tokens')
                    connection.close.assert_called_once()
                    if isinstance(returned, int):
                        response.close.assert_called_once()
        self.login.assert_not_called()

    def test_invalid_paths_descriptors_and_reconfigured_deck_fail_before_dial(self):
        payload = {'model': DESCRIPTOR['model']}
        with patch('integrations.decks.http.client.HTTPConnection') as dial:
            for descriptor, path in (({**DESCRIPTOR, 'url': 'http://127.0.0.1:1'}, '/v1/messages'),
                                     (DESCRIPTOR, 'https://127.0.0.1:1/v1/messages'),
                                     ({**DESCRIPTOR, 'instance': 'f' * 24}, '/v1/messages')):
                with self.assertRaises(ValueError), self.decks.open_model(descriptor, path, payload):
                    self.fail('An invalid destination was opened')
            dial.assert_not_called()
        self.proof.assert_not_called()

        with patch('integrations.decks.http.client.HTTPConnection') as dial:
            def reconfigure():
                self.decks.profiles[DESCRIPTOR['deck']]['url'] = 'http://100.64.0.40:8790'
            dial.return_value.connect.side_effect = reconfigure
            with self.assertRaisesRegex(PairedModelError, 'changed'), self.decks.open_model(DESCRIPTOR, '/v1/messages', payload):
                self.fail('A changed deck was used')
            dial.return_value.request.assert_not_called()

    def test_generation_can_fail_over_before_connect_but_sends_one_post(self):
        identity = DESCRIPTOR['deck']
        self.decks.profiles[identity]['urls'] = [ALTERNATE]
        first, second = Mock(), Mock()
        first.connect.side_effect = ConnectionRefusedError
        response = second.getresponse.return_value
        response.status = 200
        response.getheader.side_effect = {
            'X-DeckAway-Instance': DESCRIPTOR['instance'], 'X-DeckAway-Model-Profile': DESCRIPTOR['profile'],
        }.get
        with patch('integrations.decks.http.client.HTTPConnection', side_effect=(first, second)) as dial:
            with self.decks.open_model(DESCRIPTOR, '/v1/messages', {'model': DESCRIPTOR['model']}) as received:
                self.assertIs(received, response)
            self.assertEqual(dial.call_args_list, [call('100.64.0.20', 8790, timeout=4),
                                                   call('192.168.2.10', 8790, timeout=4)])
        self.assertEqual(self.proof.call_args_list, [call(URL, PAIR, True), call(ALTERNATE, PAIR, False)])
        self.assertIn((identity, URL), self.decks.down)
        first.request.assert_not_called()
        first.close.assert_called_once()
        second.request.assert_called_once()
        self.assertEqual(second.request.call_args.args[3]['Origin'], ALTERNATE)

    def test_generation_never_tries_the_alternate_after_a_post_disconnect(self):
        identity = DESCRIPTOR['deck']
        self.decks.profiles[identity]['urls'] = [ALTERNATE]
        with patch('integrations.decks.http.client.HTTPConnection') as dial:
            dial.return_value.getresponse.side_effect = http.client.RemoteDisconnected
            with self.assertRaisesRegex(PairedModelError, 'did not respond'), self.decks.open_model(
                DESCRIPTOR, '/v1/messages', {'model': DESCRIPTOR['model']}
            ):
                self.fail('A dropped response was opened')
            dial.assert_called_once_with('100.64.0.20', 8790, timeout=4)
            dial.return_value.request.assert_called_once()
        self.proof.assert_called_once_with(URL, PAIR, True)

    def test_catalog_is_authenticated_and_bound_to_the_saved_installation(self):
        catalog = {'instance': DESCRIPTOR['instance'], 'name': 'RED', 'models': []}
        with patch('integrations.deck_transport.http_request', return_value=(200, {}, json.dumps(catalog).encode())) as get:
            self.assertEqual(self.decks.model_catalog(DESCRIPTOR['deck']), catalog)
            self.assertEqual(get.call_args.args, (URL, 'GET', '/api/model_catalog'))
            self.assertEqual(get.call_args.kwargs['headers']['Cookie'], 'cc_auth=panel-cookie')
            get.return_value = (200, {}, json.dumps({**catalog, 'instance': 'f' * 24}).encode())
            with self.assertRaisesRegex(PairedModelError, 'did not match'):
                self.decks.model_catalog(DESCRIPTOR['deck'])
        self.proof.assert_called_once_with(URL, PAIR, True)
        self.login.assert_not_called()

    def test_catalog_fails_over_after_failed_connection_and_proves_alternate(self):
        identity = DESCRIPTOR['deck']
        self.decks.profiles[identity]['urls'] = [ALTERNATE]
        catalog = {'instance': DESCRIPTOR['instance'], 'name': 'RED', 'models': []}
        replies = (Unreachable, (200, {}, json.dumps(catalog).encode()))
        with patch('integrations.deck_transport.http_request', side_effect=replies) as request:
            self.assertEqual(self.decks.model_catalog(identity), catalog)
            self.assertEqual([item.args[:3] for item in request.call_args_list], [
                (URL, 'GET', '/api/model_catalog'), (ALTERNATE, 'GET', '/api/model_catalog'),
            ])
        self.assertEqual(self.proof.call_args_list, [call(URL, PAIR, True), call(ALTERNATE, PAIR, False)])
        self.assertIn((identity, URL), self.decks.down)

    def test_paused_proof_cannot_be_extended_by_reusing_it(self):
        deadline = time.monotonic() + 15
        self.decks._model_authentication(DESCRIPTOR['deck'], DESCRIPTOR['instance'], deadline)
        stamp = self.decks.proven[DESCRIPTOR['deck']][URL]
        self.decks._model_authentication(DESCRIPTOR['deck'], DESCRIPTOR['instance'], deadline)
        self.assertEqual(self.decks.proven[DESCRIPTOR['deck']][URL], stamp)
        self.proof.assert_called_once()

    def test_legacy_manual_server_connect_timeout_does_not_wait_for_generation_timeout(self):
        profiles = LMStudio(self.directory / 'profiles')
        manual = profiles.save({'url': 'http://100.64.0.20:1234', 'name': 'Old server'})
        relay = Relay(self.directory / 'profiles', profiles)
        with patch('integrations.relay.http.client.HTTPConnection') as dial:
            dial.return_value.connect.side_effect = TimeoutError
            with self.assertRaises(TimeoutError), relay._open(manual, '/v1/messages', {'model': 'test'}, {}):
                self.fail('Unreachable manual endpoint yielded a response')
            dial.assert_called_once_with('100.64.0.20', 1234, timeout=4)
            dial.return_value.request.assert_not_called()
            dial.return_value.close.assert_called_once()
