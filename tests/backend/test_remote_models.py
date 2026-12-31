from contextlib import closing, nullcontext
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from integrations.decks import RemoteDecks
from integrations.lmstudio import LMStudio
from integrations.relay import PairedModelError, Relay, read_json
from integrations.remote_models import INSTANCE_HEADER, PROFILE_HEADER
from support import PanelCase


MODEL = 'qwen/qwen3.8-27b'
MODEL_KEY = 'fixture-provider-credential'
RELEASE = 'verified-release'
CONNECTION = 'a' * 24
FIRST_EVENT = b'event: content_block_delta\ndata: {"type":"content_block_delta","delta":{"text":"ready"}}\n\n'
LAST_EVENT = b'event: message_stop\ndata: {"type":"message_stop"}\n\n'


class ReservationTests(PanelCase):
    def test_expired_login_and_forgotten_lease_are_recovered_with_the_same_key(self):
        remote = Mock()
        ok = lambda status: nullcontext(SimpleNamespace(status=status))
        remote.open_model.side_effect = [PairedModelError(503, 'expired'), ok(200), ok(409), ok(200), ok(200)]
        with patch.object(self.panel, 'remote_decks', remote), patch.object(self.panel, 'model_request', return_value=nullcontext()):
            with self.panel.exclusive_worker({'paired_model': {'model': MODEL}}) as renew:
                renew()
        calls = remote.open_model.call_args_list
        self.assertEqual([call.args[2]['action'] for call in calls], ['take', 'take', 'heartbeat', 'take', 'close'])
        self.assertEqual(len({call.kwargs['lease_key'] for call in calls}), 1)
        self.assertTrue(all(10 < call.kwargs['timeout'] <= 15 for call in calls))

    def test_one_provider_reserves_for_local_and_remote_workers(self):
        from integrations.local_worker import HEARTBEAT_TTL, WorkerError
        reserve = self.panel.reserve_model
        identity = 'c' * 24
        with patch.object(self.panel.time, 'monotonic', return_value=1) as clock:
            reserve(identity, 'take', 'a' * 64)
            with self.assertRaises(WorkerError) as busy:
                reserve(identity, 'take', 'b' * 64)
            self.assertEqual(busy.exception.status, 429)
            clock.return_value += HEARTBEAT_TTL - 1
            reserve(identity, 'heartbeat', 'a' * 64)
            clock.return_value += 2
            self.assertTrue(self.panel.model_busy(identity))
            clock.return_value += HEARTBEAT_TTL
            reserve(identity, 'take', 'b' * 64)
            with self.assertRaises(WorkerError):
                reserve(identity, 'close', 'a' * 64)
            reserve(identity, 'close', 'b' * 64)
            self.assertFalse(self.panel.model_busy(identity))
            self.panel._local_requests[identity] = 1
            with self.assertRaises(WorkerError):
                reserve(identity, 'take', 'a' * 64)


class RemoteModelsTests(PanelCase):
    def serve(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def shutdown():
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.addCleanup(shutdown)
        return server

    def setUp(self):
        super().setUp()
        test = self
        self.forwarded = []
        self.finish = threading.Event()
        self.panel.list_sessions = Mock(return_value=[])
        self.enterContext(patch.object(self.panel.Handler, 'log_message'))

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                test.forwarded.append((self.path, payload, dict(self.headers)))
                self.send_response(200)
                if payload.get('stream'):
                    self.send_header('Content-Type', 'text/event-stream')
                    self.end_headers()
                    self.wfile.write(FIRST_EVENT)
                    self.wfile.flush()
                    if test.finish.wait(5):
                        self.wfile.write(LAST_EVENT)
                    return
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"input_tokens":12}' if self.path.endswith('/count_tokens')
                                 else b'{"content":[{"type":"text","text":"summary"}]}')

        model = self.serve(Model)
        self.addCleanup(self.finish.set)
        self.model_url = f'http://127.0.0.1:{model.server_port}'
        self.provider = self.serve(self.panel.Handler)
        self.origin = f'http://127.0.0.1:{self.provider.server_port}'
        self.instance = self.panel.own_instance()
        self.profile = self.panel.model_service().register_managed(
            RELEASE, 'Qwen local', self.model_url, MODEL, MODEL_KEY, 65536)
        self.release = {'id': RELEASE, 'profile_id': self.profile, 'url': self.model_url, 'model': MODEL}
        self.manager = SimpleNamespace(status=Mock(return_value={
            'active': RELEASE, 'running': True, 'releases': [self.release],
        }), available=Mock(return_value=True), selected=Mock(return_value=True))
        self.panel.local_model_service = Mock(return_value=self.manager)
        self.owner = {'Cookie': 'cc_auth=' + self.panel.make_token(), 'Origin': self.origin}
        self.pin = {**self.owner, INSTANCE_HEADER: self.instance, PROFILE_HEADER: self.profile}

    def request(self, method, path, body=None, headers=None, *, omit_body=False):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        with closing(http.client.HTTPConnection(*self.provider.server_address, timeout=3)) as connection:
            headers = {'Content-Type': 'application/json', **(headers or {})}
            if omit_body:
                connection.putrequest(method, path)
                for name, value in headers.items():
                    for header_value in value if isinstance(value, tuple) else (value,):
                        connection.putheader(name, header_value)
                connection.endheaders()
            else:
                connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), json.loads(response.read())

    def connect(self):
        # The product only permits actual private or Tailscale addresses. This fixture allows just its own
        # loopback destination while retaining the real pair challenge, sign-in, and authenticated HTTP.
        self.enterContext(patch('integrations.decks.deck_url', side_effect=lambda url: url if url == self.origin else None))
        status, _, pair = self.request('POST', '/api/pair', {}, self.owner)
        self.assertEqual(status, 200)
        remote = RemoteDecks(self.home / 'consumer-decks', 'http://127.0.0.1:1')
        remote.profiles[CONNECTION] = {
            'id': CONNECTION, 'url': self.origin, 'name': 'RED', 'instance': self.instance,
            'username': 'ignored', 'password': 'must-not-send',
            'pair': {'id': pair['id'], 'key': pair['key']},
        }
        remote.login = Mock(side_effect=AssertionError('A paired model must never send a computer password'))
        return remote

    def selection(self):
        return {'deck': CONNECTION, 'instance': self.instance, 'profile': self.profile, 'model': MODEL}

    def test_catalog_only_lists_the_verified_active_release_and_no_credentials(self):
        manual = self.panel.model_service().save({'name': 'Manual LM Studio', 'url': self.model_url, 'key': 'manual-key'})
        self.assertEqual(self.request('GET', '/api/model_catalog')[0], 401)
        status, _, catalog = self.request('GET', '/api/model_catalog', headers=self.owner)
        self.assertEqual(status, 200)
        self.assertEqual(catalog['instance'], self.instance)
        self.assertEqual(catalog['models'], [{'profile': self.profile, 'model': MODEL, 'name': 'Qwen local',
                                              'context_length': 65536, 'tool_tested': True}])
        for private in (MODEL_KEY, self.model_url, manual['id']):
            self.assertNotIn(private, json.dumps(catalog))
        self.manager.available.return_value = False
        self.assertEqual(self.request('GET', '/api/model_catalog', headers=self.owner)[2]['models'], [])

    def test_remote_reservation_survives_busy_streams_and_provider_restart(self):
        from integrations.local_worker import WorkerError
        remote = self.panel.remote_decks = self.connect()
        slot = remote.slot(CONNECTION)
        while slot.acquire(blocking=False):
            self.addCleanup(slot.release)
        profile = {'id': 'd' * 24, 'paired_model': self.selection()}
        with patch.object(self.panel, 'model_request', return_value=nullcontext()), \
                patch.object(remote, 'open_model', wraps=remote.open_model) as opened:
            with self.panel.exclusive_worker(profile) as renew:
                self.assertGreater(opened.call_args.kwargs['timeout'], 10)
                self.assertTrue(self.panel.model_busy(self.profile))
                self.panel._model_seats.clear()
                renew()
                self.assertTrue(self.panel.model_busy(self.profile))
                self.panel._model_seats.clear()
                self.panel.reserve_model(self.profile, 'take', 'b' * 64)
                with self.assertRaises(WorkerError) as busy:
                    renew()
                self.assertEqual(busy.exception.status, 429)
            self.panel.reserve_model(self.profile, 'close', 'b' * 64)

    def test_provider_lease_blocks_a_second_computer_between_requests(self):
        def lease(action, key='a' * 64):
            return self.request('POST', '/api/model_lease', {'model': MODEL, 'action': action}, {**self.pin, 'X-DeckAway-Lease': key})

        status, _, receipt = lease('take')
        self.assertEqual(status, 200)
        self.assertTrue(self.request('GET', '/api/model_catalog', headers=self.owner)[2]['models'][0]['busy'])
        self.assertNotIn('a' * 64, json.dumps(receipt))
        self.assertEqual(lease('take', 'b' * 64)[0], 429)
        self.assertEqual(lease('close', 'wrong')[0], 409)
        self.assertEqual(lease('heartbeat')[0], 200)
        self.assertEqual(lease('close')[0], 200)
        self.assertFalse(self.panel.model_busy(self.profile))

    def test_headers_and_size_are_validated_before_reading_the_request_body(self):
        target = '/api/model_messages'
        for supplied, expected in [
            ({}, 401),
            ({**self.pin, 'Origin': 'http://example.test'}, 403),
            ({**self.pin, 'Origin': ''}, 403),
            ({**self.pin, INSTANCE_HEADER: 'c' * 24}, 409),
            ({**self.pin, PROFILE_HEADER: 'not-a-profile'}, 400),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(self.request('POST', target, headers={**supplied, 'Content-Length': '100'},
                                              omit_body=True)[0], expected)
        self.assertEqual(self.request('POST', target, headers={**self.pin, 'Content-Length': '16777217'},
                                      omit_body=True)[0], 413)
        for framing, expected in [
            ({'Content-Length': 'invalid'}, 400),
            ({'Content-Length': ('100', '100')}, 400),
            ({'Transfer-Encoding': 'chunked'}, 411),
        ]:
            with self.subTest(framing=framing):
                self.assertEqual(self.request('POST', target, headers={**self.pin, **framing},
                                              omit_body=True)[0], expected)
        self.assertEqual(self.request('POST', target, {'model': 'different'}, self.pin)[0], 400)
        for route in ('model_messages', 'model_count_tokens', '%6dodel_messages'):
            status, _, body = self.request('POST', f'/deck/{CONNECTION}/api/{route}', {'model': MODEL}, self.pin)
            self.assertEqual((status, body['error']), (502, 'Model streams require a saved paired-model binding'))
        self.assertEqual(self.forwarded, [])

    def test_catalog_lists_unavailable_computers_individually(self):
        deck_ids = [str(i) * 24 for i in range(4)]
        peers = [{'id': identity, 'name': f'Peer {i}'} for i, identity in enumerate(deck_ids)]
        outcomes = {
            deck_ids[0]: {'instance': self.instance, 'name': 'Peer 0', 'models': []},
            deck_ids[1]: PairedModelError(404, 'use newer provider'),
            deck_ids[2]: PairedModelError(412, 'pair needed'),
            deck_ids[3]: OSError('network down'),
        }

        def read(identity):
            result = outcomes[identity]
            if isinstance(result, Exception):
                raise result
            return result

        self.panel.remote_decks = SimpleNamespace(status=lambda: {'decks': peers}, model_catalog=read)
        rows = self.request('GET', '/api/remote_models', headers=self.owner)[2]['computers']
        self.assertEqual([row['status'] for row in rows], ['stopped', 'unsupported', 'unpaired', 'offline'])
        self.assertTrue(all(row['models'] == [] for row in rows))

    def test_the_model_beside_the_limits_is_checked_without_writing_and_asks_each_computer_once(self):
        def settled():
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                answer = self.request('GET', '/api/local_now', headers=self.owner)[2]
                if answer['checked']:
                    return answer
                time.sleep(0.01)
            self.fail('the check did not end')

        row = {'profile': 'b' * 24, 'model': 'far/model', 'name': 'Far model', 'context_length': 4096, 'tool_tested': True}
        catalog = Mock(return_value={'instance': 'c' * 24, 'models': [row]})
        self.panel.remote_decks = SimpleNamespace(status=lambda: {'decks': [{'id': CONNECTION, 'name': 'RED'}]}, model_catalog=catalog)
        profiles = self.panel.model_service()
        # One model of that computer is saved here, another is not.
        profiles.register_paired(self.panel.paired_profile_metadata(
            {'deck': CONNECTION, 'instance': 'c' * 24, 'profile': 'd' * 24, 'model': 'old/model'}, {**row, 'model': 'old/model', 'name': 'Old'}, 'RED'))
        profiles.save({'name': 'Studio', 'url': self.model_url, 'key': 'manual-key'})
        self.manager.status.return_value['running'] = False
        before = profiles.path.read_bytes()
        self.assertEqual(self.request('GET', '/api/local_now')[0], 401)
        with patch('integrations.lmstudio.models', side_effect=OSError(self.model_url)) as ask, patch.object(profiles, 'probe') as probe:
            answer = settled()
            self.assertEqual(ask.call_args.args, (self.model_url, 'manual-key'))
        self.assertEqual(answer['model'], {'name': 'Far model · RED', 'state': 'ready', 'tokens_per_second': None})
        self.assertEqual(catalog.call_count, 1)
        probe.assert_not_called()
        self.assertEqual(profiles.path.read_bytes(), before)
        for secret in (self.model_url, 'manual-key', MODEL_KEY, 'b' * 24, CONNECTION):
            self.assertNotIn(secret, json.dumps(answer))

    def test_the_model_beside_the_limits_never_breaks_the_page(self):
        with patch.object(self.panel, 'model_service', side_effect=ValueError('http://secret-address')), patch('builtins.print') as log:
            self.assertEqual(self.panel.local_now(), {'checked': True, 'model': None})
        self.assertNotIn('secret-address', str(log.call_args_list))

    def test_managed_endpoint_must_still_be_owned_after_connecting(self):
        # The saved state picks the model; the one slow check is the decisive one, on the connected socket.
        self.manager.available.side_effect = [False]
        status, headers, _ = self.request('POST', '/api/model_messages', {'model': MODEL}, self.pin)
        self.assertEqual((status, headers[INSTANCE_HEADER], headers[PROFILE_HEADER]),
                         (503, self.instance, self.profile))
        self.assertEqual(self.forwarded, [])
        self.assertEqual(self.panel._local_requests, {})

    def test_attach_revalidates_exact_selection_preserves_manual_and_uses_anthropic_for_summaries(self):
        self.panel.remote_decks = self.connect()
        profiles = self.panel.model_service()
        manual = profiles.save({'name': 'Manual LM Studio', 'url': self.model_url, 'key': 'manual-key'})
        old = profiles.get(manual['id'])
        status, _, listing = self.request('GET', '/api/remote_models', headers=self.owner)
        self.assertEqual(status, 200)
        self.assertEqual(listing['computers'][0]['status'], 'online')
        selection = self.selection()
        for invalid in (dict(selection, model='other'), dict(selection, instance='c' * 24),
                        dict(selection, url=self.model_url), dict(selection, key='do-not-use')):
            self.assertEqual(self.request('POST', '/api/remote_model_attach', invalid, self.owner)[0], 400)
        status, _, attached = self.request('POST', '/api/remote_model_attach', selection, self.owner)
        self.assertEqual(status, 200)
        profile = attached['profile']
        self.assertEqual((profile['name'], profile['paired_model'], profile['url'], profile['key_saved']),
                         ('Qwen local · RED', selection, '', False))
        again = self.request('POST', '/api/remote_model_attach', selection, self.owner)[2]
        self.assertEqual(again['profile']['id'], profile['id'])
        self.assertEqual(profiles.get(manual['id']), old)
        self.assertEqual(self.request('POST', '/api/lm_save',
                                      {'id': profile['id'], 'url': self.model_url}, self.owner)[0], 400)
        self.assertEqual(self.request('POST', '/api/lm_test', {'id': profile['id']}, self.owner)[0], 400)
        self.panel.list_sessions.return_value = [{'source': {'profile': profile['id']}}]
        self.assertEqual(self.request('POST', '/api/lm_remove', {'id': profile['id']}, self.owner)[0], 400)
        self.panel.saved_source = Mock(return_value={'kind': 'lmstudio', 'profile': profile['id'], 'model': MODEL})
        summary = self.panel.summary_model('agent', 'claude')
        self.assertEqual(summary['complete']('own provider only'), 'summary')
        self.assertEqual(self.forwarded[0][0], '/v1/messages')
        self.assertEqual(self.forwarded[0][1]['messages'], [{'role': 'user', 'content': 'own provider only'}])

    def test_paired_relay_streams_before_completion_and_releases_provider_lease(self):
        remote = self.connect()
        directory = self.home / 'consumer-profiles'
        profiles = LMStudio(directory)
        identity = profiles.register_paired({
            'name': 'Qwen · RED', 'paired_model': self.selection(),
            'models': [{'id': MODEL, 'context_length': 65536, 'tool_tested': True}],
        })
        relay = Relay(directory, profiles, open_remote=remote.open_model)
        relay.start()
        self.addCleanup(relay.close)
        binding = relay.bindings.create(profiles.get(identity), MODEL)
        token = read_json(relay.config, {})['token']
        headers = {'Authorization': 'Bearer ' + token, 'x-api-key': 'ignored-local-key',
                   'Content-Type': 'application/json', 'Anthropic-Version': '2023-06-01'}
        with closing(http.client.HTTPConnection(*relay.server.server_address, timeout=3)) as connection:
            prefix = f'/providers/{binding}/v1/messages'
            connection.request('POST', prefix + '/count_tokens', json.dumps({'model': MODEL}), headers)
            answer = connection.getresponse()
            self.assertEqual((answer.status, json.loads(answer.read())), (200, {'input_tokens': 12}))
            payload = {'model': MODEL, 'stream': True, 'output_config': {'effort': 'high'}, 'messages': [
                {'role': 'user', 'content': 'one'}, {'role': 'system', 'content': 'mid-turn instruction'},
            ]}
            connection.request('POST', prefix, json.dumps(payload), headers)
            answer = connection.getresponse()
            self.assertEqual(answer.status, 200)
            self.assertEqual(answer.read(len(FIRST_EVENT)), FIRST_EVENT)
            self.assertTrue(self.panel.model_profile_in_use(self.profile))
            marker = list((self.panel._model_relay.directory / 'live-requests').glob('*.json'))
            self.assertEqual(len(marker), 1)
            self.assertEqual(read_json(marker[0], {})['profile'], self.profile)
            path, sent, forwarded_headers = self.forwarded[-1]
            self.assertEqual(path, '/v1/messages')
            self.assertEqual(sent['system'], 'mid-turn instruction')
            self.assertEqual(sent['output_config']['effort'], 'xhigh')
            self.assertEqual(forwarded_headers['Authorization'], 'Bearer ' + MODEL_KEY)
            self.assertEqual(forwarded_headers['x-api-key'], MODEL_KEY)
            self.assertNotIn('Cookie', forwarded_headers)
            self.finish.set()
            self.assertEqual(answer.read(), LAST_EVENT)
        self.assertFalse(self.panel.model_profile_in_use(self.profile))
        self.assertEqual(list((self.panel._model_relay.directory / 'live-requests').glob('*.json')), [])
        remote.login.assert_not_called()

    def test_worker_discovery_lists_paired_catalog_without_importing_until_explicit_selection(self):
        self.panel.remote_decks = self.connect()
        profiles = self.panel.model_service()
        self.assertEqual([row['id'] for row in profiles.status()['profiles']], [self.profile])
        preview = next(row for row in self.panel.worker_profiles() if row.get('paired_model'))
        self.assertEqual(preview['paired_model'], self.selection())
        self.assertEqual([row['id'] for row in profiles.status()['profiles']], [self.profile])
        registered = self.panel.worker_resolve(preview)
        self.assertEqual(registered['paired_model'], self.selection())
        paired = registered['id']
        with self.panel.model_request(registered):
            self.assertTrue(self.panel.model_profile_in_use(paired))
            self.assertEqual(self.request('POST', '/api/lm_remove', {'id': paired}, self.owner)[0], 400)
        self.assertFalse(self.panel.model_profile_in_use(paired))
