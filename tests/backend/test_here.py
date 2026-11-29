import http.client
import json
import unittest

from integrations import here

ID = 'b' * 24


class HereTests(unittest.TestCase):
    def test_only_the_right_id_gets_an_answer_another_page_may_read(self):
        status, headers, body = here.answer('/api/here?id=' + ID, ID)
        self.assertEqual((status, json.loads(body), headers['Access-Control-Allow-Origin']), (200, {'same': True}, '*'))
        for path, instance in (('/api/here?id=' + 'c' * 24, ID), ('/api/here?id=', ID), ('/api/here?id=' + ID, ''), ('/api/here?id=é', ID)):
            self.assertEqual(here.answer(path, instance), (404, {}, b'{}'), path)

    def test_the_loopback_answerer_serves_that_one_question_and_nothing_of_the_panel(self):
        self.assertIsNone(here.start('0.0.0.0', 8790, lambda: ID))  # The panel itself already listens there.
        server = here.start('100.64.0.1', 0, lambda: ID)
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))

        def ask(method, path):
            link = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
            try:
                link.request(method, path)
                answer = link.getresponse()
                return answer.status, answer.getheader('Access-Control-Allow-Origin'), answer.read()
            finally:
                link.close()
        self.assertEqual(ask('GET', '/api/here?id=' + ID), (200, '*', b'{"same": true}'))
        self.assertEqual(ask('GET', '/api/here?id=' + 'c' * 24), (404, None, b'{}'))
        self.assertEqual(ask('GET', '/login')[:2], (404, None))
        self.assertEqual(ask('GET', '/api/sessions')[:2], (404, None))
        self.assertEqual(ask('OPTIONS', '/api/here?id=' + ID)[:2], (204, '*'))

    def test_a_taken_port_only_means_pages_do_not_learn_they_are_local(self):
        def taken(address, handler):
            raise OSError('in use')
        self.assertIsNone(here.start('100.64.0.1', 8790, lambda: ID, serve=taken))


class PanelHereTests(unittest.TestCase):
    def test_panel_handler_serves_here_and_options_only_on_loopback(self):
        import threading
        from unittest.mock import patch
        from support import PanelCase

        class Case(PanelCase):
            def runTest(self):
                pass
        case = Case()
        case.setUp()
        try:
            with patch.object(case.panel.Handler, 'log_message'), \
                 patch.object(case.panel, 'own_instance', return_value=ID):
                server = case.panel.PanelHTTPServer(('127.0.0.1', 0), case.panel.Handler)
                server.daemon_threads = True
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    def ask(method, path, headers=None):
                        link = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
                        try:
                            link.request(method, path, headers=headers or {})
                            ans = link.getresponse()
                            return ans.status, ans.getheader('Access-Control-Allow-Origin'), ans.getheader('Access-Control-Allow-Private-Network'), ans.read()
                        finally:
                            link.close()
                    self.assertEqual(ask('GET', '/api/here?id=' + ID), (200, '*', 'true', b'{"same": true}'))
                    self.assertEqual(ask('OPTIONS', '/api/here?id=' + ID)[:3], (204, '*', 'true'))
                    self.assertEqual(ask('OPTIONS', '/api/sessions')[0], 405)
                    # Via a proxy header it is refused even on loopback.
                    self.assertEqual(ask('GET', '/api/here?id=' + ID, {'X-Forwarded-For': '1.2.3.4'})[0], 401)
                    self.assertEqual(ask('OPTIONS', '/api/here?id=' + ID, {'X-Forwarded-For': '1.2.3.4'})[0], 405)
                    # Non-loopback clients must never receive /api/here answers.
                    with patch.object(case.panel.Handler, 'is_loopback_client', return_value=False):
                        self.assertEqual(ask('GET', '/api/here?id=' + ID)[0], 401)
                        self.assertEqual(ask('OPTIONS', '/api/here?id=' + ID)[0], 405)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == '__main__':
    unittest.main()
