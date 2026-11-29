"""Rules from AGENTS.md that a reader can break without noticing, checked on the source itself."""
import ast
import contextlib
import importlib.util
import io
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

from support import PanelCase, ROOT

SOURCES = sorted([*ROOT.glob('panel/*.py'), *ROOT.glob('integrations/*.py')])


def calls(tree, attribute):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == attribute \
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'subprocess':
            yield node


class SourceRulesTests(unittest.TestCase):
    def trees(self):
        for path in SOURCES:
            yield path.relative_to(ROOT), ast.parse(path.read_text(), str(path))

    def test_child_processes_never_use_a_shell_and_never_inherit_stdin(self):
        # A child that inherits the panel's stdin can wait for input that never comes (gh, git prompts).
        problems = []
        for path, tree in self.trees():
            for node in calls(tree, 'run'):
                names = {keyword.arg for keyword in node.keywords}
                if None in names:
                    continue  # **options: the caller's own check applies
                if 'shell' in names:
                    problems.append(f'{path}:{node.lineno} shell=')
                if not names & {'input', 'stdin'}:
                    problems.append(f'{path}:{node.lineno} no input')
        self.assertEqual(problems, [])

    def test_integrations_never_import_the_panel(self):
        # Services get their collaborators passed in; importing panel back would make a cycle.
        problems = []
        for path, tree in self.trees():
            if path.parts[0] != 'integrations':
                continue
            for node in ast.walk(tree):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                problems += [f'{path}:{node.lineno}' for name in names if name.split('.')[0] == 'panel']
        self.assertEqual(problems, [])


class BundleRulesTests(unittest.TestCase):
    def build(self):
        spec = importlib.util.spec_from_file_location('build_panel', ROOT / 'scripts/build-panel.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_bundle_rejects_a_file_left_out_and_a_name_declared_twice(self):
        build = self.build()
        with tempfile.TemporaryDirectory(dir='/tmp') as directory:
            source = Path(directory)
            for name in (*build.SCRIPTS, 'app.js'):
                (source / name).write_text(f'function only_{name.replace(".", "_").replace("-", "_")}(){{}}\n')
            build.check_scripts(source)
            (source / 'hub.js').write_text('let sessions=[];\n')
            (source / 'app.js').write_text('let sessions=[];\n')
            with self.assertRaisesRegex(SystemExit, 'sessions is declared at top level in both hub.js and app.js'):
                build.check_scripts(source)
            (source / 'app.js').write_text('\n')
            (source / 'new.js').write_text('\n')
            with self.assertRaisesRegex(SystemExit, 'new.js'):
                build.check_scripts(source)


class FailureLogTests(PanelCase):
    def test_an_unexpected_error_is_logged_by_place_without_its_text(self):
        def broken():
            raise KeyError('secret-token-123')
        request = SimpleNamespace(command='POST', path='/deck/x/c/signed-path/t/ws?token=abc')
        stderr = io.StringIO()
        try:
            broken()
        except KeyError as error:
            with contextlib.redirect_stderr(stderr):
                self.panel.Handler.log_failure(request, error)
        line = stderr.getvalue()
        self.assertIn('500 POST /deck/x/c/***/t/ws: KeyError at test_code_rules.py:', line)
        self.assertIn(' broken', line)
        for secret in ('secret-token-123', 'signed-path', 'token=abc'):
            self.assertNotIn(secret, line)

    def test_protocol_and_timeout_hardening(self):
        from unittest.mock import Mock
        import subprocess
        # Isolated terminal CSP forbids foreign framing.
        self.assertIn("frame-ancestors 'self'", self.panel.SANDBOX)
        # 204 responses must not send Content-Length (RFC 9110).
        sent = []
        fake = SimpleNamespace(
            send_response=lambda code: sent.append(('status', code)),
            send_header=lambda k, v: sent.append(('header', k, v)),
            end_headers=lambda: sent.append(('end',)),
            wfile=SimpleNamespace(write=lambda b: sent.append(('body', b))),
        )
        self.panel.Handler.send_body(fake, 204, b'', 'application/json')
        self.assertFalse(any(item[0] == 'header' and item[1].lower() == 'content-length' for item in sent))
        self.assertFalse(any(item[0] == 'body' for item in sent))
        # Action timeouts must not leak subprocess argv in the JSON error body.
        sent_json = []
        handler = SimpleNamespace(
            path='/api/check_update',
            headers={'Content-Type': 'application/json', 'Content-Length': '2'},
            close_connection=False,
            authorized=lambda: True,
            same_origin=lambda: True,
            read_body=lambda n: b'{}',
            language=lambda: 'en',
            send_json=lambda code, obj: sent_json.append((code, obj)),
            log_failure=Mock(),
        )
        with unittest.mock.patch.dict(self.panel.ACTIONS, {'check_update': Mock(side_effect=subprocess.TimeoutExpired(['secret-cmd', '--token=xyz'], 5))}):
            self.panel.Handler.post_request(handler)
        self.assertEqual(sent_json[0][0], 400)
        self.assertNotIn('secret-cmd', sent_json[0][1]['error'])
        self.assertNotIn('token=xyz', sent_json[0][1]['error'])


if __name__ == '__main__':
    unittest.main()
