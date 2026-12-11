"""Run the hook-inspection CLI against isolated synthetic configurations."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'scripts' / 'extension_hooks.py'


class ExtensionHookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / '.specify' / 'extensions.yml'

    def write_config(self, content):
        self.config.parent.mkdir(exist_ok=True)
        self.config.write_text(content)

    def inspect(self, phase):
        child = subprocess.run([sys.executable, str(CLI), phase, '--project-root', str(self.root)],
                               capture_output=True, text=True, check=True, cwd=self.root)
        return json.loads(child.stdout)

    def test_missing_config_and_empty_event_are_quiet(self):
        self.assertEqual(self.inspect('before_plan'), {'status': 'absent', 'message': '', 'hooks': []})
        self.write_config('hooks: {after_plan: []}')
        self.assertEqual(self.inspect('before_plan'), {'status': 'empty', 'message': '', 'hooks': []})

    def test_malformed_config_reports_that_mandatory_hooks_were_not_checked(self):
        for text in ('hooks: [', 'hooks: []', 'hooks: {before_plan: [not-a-mapping]}',
                     'hooks: {before_plan: [{optional: false}]}'):
            with self.subTest(config=text):
                self.write_config(text)
                result = self.inspect('before_plan')
                self.assertEqual(result['status'], 'invalid')
                self.assertEqual(result['hooks'], [])
                self.assertIn('.specify/extensions.yml', result['message'])
                self.assertIn('包括必需钩子', result['message'])

    def test_native_invocations_and_event_order_preserve_optional_and_required_hooks(self):
        self.write_config('''
hooks:
  before_plan:
    - {extension: fixture, command: speckit.fixture.first, optional: false, priority: 99}
    - {extension: fixture, command: speckit.fixture.second, description: Run on request, optional: true, priority: 1}
    - {extension: fixture, command: speckit.fixture.disabled, enabled: false, optional: false}
  after_plan:
    - {extension: fixture, command: speckit.fixture.after, optional: false}
''')
        (self.config.parent / 'init-options.json').write_text('{"ai":"codex","ai_skills":true}')
        result = self.inspect('before_plan')
        self.assertEqual(result['status'], 'ready')
        self.assertEqual([h['command'] for h in result['hooks']], ['speckit.fixture.first', 'speckit.fixture.second'])
        self.assertEqual([h['optional'] for h in result['hooks']], [False, True])
        self.assertEqual([h['invocation'] for h in result['hooks']], ['$speckit-fixture-first', '$speckit-fixture-second'])
        self.assertIn('EXECUTE_COMMAND: speckit.fixture.first', result['message'])
        self.assertIn('Run on request', result['message'])
        self.assertEqual([h['command'] for h in self.inspect('after_plan')['hooks']], ['speckit.fixture.after'])

    def test_conditions_remain_native_even_if_environment_would_satisfy_them(self):
        # The generated skill contract never evaluates a non-empty condition.
        self.write_config('''
hooks:
  before_plan:
    - {command: speckit.fixture.conditional, condition: "env.PATH is set"}
    - {command: speckit.fixture.null, condition: null}
    - {command: speckit.fixture.empty, condition: ""}
''')
        result = self.inspect('before_plan')
        self.assertEqual([h['command'] for h in result['hooks']], ['speckit.fixture.null', 'speckit.fixture.empty'])
        self.assertNotIn('conditional', result['message'])

    def test_cli_inspects_without_running_the_command(self):
        self.write_config('hooks: {before_plan: [{command: "touch hook-was-run", optional: false}]}')
        result = self.inspect('before_plan')
        self.assertEqual(result['hooks'][0]['command'], 'touch hook-was-run')
        self.assertFalse((self.root / 'hook-was-run').exists())

    def test_native_skills_route_both_phases_to_the_inspector(self):
        manifest = json.loads((ROOT / '.specify/integrations/codex.manifest.json').read_text())
        for relative in manifest['files']:
            skill = ROOT / relative
            event = skill.parent.name.removeprefix('speckit-')
            with self.subTest(skill=relative):
                text = skill.read_text()
                self.assertIn(f'scripts/extension_hooks.py before_{event}', text)
                self.assertIn(f'scripts/extension_hooks.py after_{event}', text)


if __name__ == '__main__':
    unittest.main()
