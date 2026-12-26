"""Isolated contract tests for the v0.2 flow guardrails.

Run with the probe venv's Python: python -m unittest discover -s tests -v.
All project files, repositories, run state and evidence live in TemporaryDirectory.
Native execution is represented by a fake Popen; no model or real repo is used.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
flow = importlib.import_module('flow')


class FlowFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='flow-contract-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        root_patch = patch.object(flow, 'ROOT', self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.repo = self.root / 'repositories' / 'fixture'
        (self.repo / 'src').mkdir(parents=True)
        (self.repo / 'src' / 'one.py').write_text('value = 1\n')
        (self.repo / 'src' / 'two.py').write_text('value = 2\n')
        config = self.root / '.specify' / 'flow.local.yml'
        config.parent.mkdir(parents=True)
        config.write_text(yaml.safe_dump({'repositories': {'fixture': str(self.repo)}}))
        self.feature_arg = 'specs/001-contract'
        self.f = self.root / self.feature_arg
        self.f.mkdir(parents=True)
        self.write_doc('spec.md', {
            'sources': ['fixture://current-user-request'],
            'repositories': ['fixture'],
            'ui': {'confirmed': True, 'needed': False},
        }, '# 需求\n把范围内的行为修改为已确认规则。\n')
        self.write_doc('plan.md', {'api': {'confirmed': True, 'needed': False}},
                       '# 实施计划\n按任务执行并验证。\n')
        self.write_tasks(self.task())
        self.sequence = 0

    def write_doc(self, name, meta, body):
        # Build the source format independently of flow.write_document.
        (self.f / name).write_text('---\n' + yaml.safe_dump(
            meta, allow_unicode=True, sort_keys=False) + '---\n' + body)

    def edit_meta(self, name, **changes):
        meta, body = flow.document(self.f / name)
        meta.update(changes)
        self.write_doc(name, meta, body)

    def task(self, task_id='T001', *, dependencies=(), scope=('src/one.py',),
             kinds=('实现', '总体验证'), status='待开发', independent=False):
        return {'id': task_id, 'title': '验证可观察行为 ' + task_id,
                '仓库': 'fixture', '范围': list(scope), '依赖': list(dependencies),
                '类型': list(kinds), '独立检查': '是' if independent else '否',
                '验证命令': ['python -m unittest'], '状态': status,
                '下一步': '执行当前任务', '阻塞': '无', '证据': []}

    def write_tasks(self, *items):
        chunks = ['# Tasks\n\n## 实施\n']
        for item in items:
            mark = 'x' if item['状态'] == '已完成' else ' '
            lines = [f"- [{mark}] {item['id']} {item['title']}"]
            for key in flow.FIELDS:
                value = item[key]
                rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value
                lines.append(f'  - {key}：{rendered}')
            chunks.append('\n'.join(lines) + '\n')
        (self.f / 'tasks.md').write_text('\n'.join(chunks))

    def approve(self, node):
        return flow.approval(SimpleNamespace(feature=self.feature_arg, node=node,
            quote='批准当前需求及范围', source='fixture://user-approval'))

    def approve_all(self):
        self.approve('review')
        self.approve('plan')
        flow.validate(self.f, execution=True)

    def complete(self, task='T001'):
        return flow.completed(SimpleNamespace(feature=self.feature_arg, task=task))

    def evidence(self, *, task='T001', problem='P-shared', phase='test',
                 outcome='passed', progress=True, **overrides):
        self.sequence += 1
        task_def = flow.tasks(self.f)[task]
        current = flow.context_version(self.f, self.repo, task_def)
        feature_current = flow.feature_context(self.f)
        record = {
            'attempt_id': f'attempt-{self.sequence:03d}',
            'run_id': f'native-run-{self.sequence:03d}',
            'task_id': task, 'problem_id': problem, 'phase': phase,
            'started_at': f'2026-11-10T00:00:{self.sequence:02d}+00:00',
            'outcome': outcome, 'progress': progress,
            'repair': False, 'upgrade': False, 'replan': False, 'pgid': None,
            'context_version': current, 'after_context': current,
            'feature_context': feature_current, 'after_feature_context': feature_current,
        }
        record.update(overrides)
        destination = self.f / 'evidence' / record['attempt_id'] / 'result.json'
        destination.parent.mkdir(parents=True)
        destination.write_text(json.dumps(record, ensure_ascii=False))
        return record

    def history(self, *, problem='P-shared', task='T001', phase='implement',
                repair=False, upgrade=False, replan=False):
        # Process liveness is a separate native integration concern.
        with patch.object(flow, 'alive_group', return_value=False):
            return flow.history_check(self.f, flow.tasks(self.f)[task], problem,
                                      phase, repair, upgrade, replan)

    def run_fake_test(self, *, stdout=None, output=None, returncode=0,
                      native_status='completed', resume=None, phase='test',
                      stderr='', discovery_error=None, selected_model='fixture-current-model',
                      effort=None, communicate_error=None, catalog_items=None, last_message=None,
                      record_selection=True):
        """Use the real execute bookkeeping with a deterministic native boundary."""
        self.approve_all()
        if phase != 'test' and record_selection:
            flow.select_model(SimpleNamespace(feature=self.feature_arg, task='T001', phase=phase,
                channel='codex-cli', model=selected_model, effort=effort,
                quote='使用夹具指定模型', source='fixture://user-model-answer'))
        run_dir = self.root / '.specify/workflows/runs/fake-native-run'
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / 'state.json').write_text(json.dumps({
            'status': native_status,
            'step_results': {'work': {'output': output if output is not None else {
                'exit_code': 0, 'stdout': 'fixture test passed', 'stderr': ''}}},
        }))
        proc = Mock(pid=99999999, returncode=returncode)
        proc.communicate.return_value = (
            stdout if stdout is not None else json.dumps({
                'run_id': 'fake-native-run', 'status': native_status}), stderr)
        if communicate_error:
            proc.communicate.side_effect = [communicate_error, ('', '')]
        args = SimpleNamespace(feature=self.feature_arg, task='T001', phase=phase,
            problem='P-shared', repair=False, upgrade=False, replan=False,
            previous=None, resume=resume, model=selected_model if phase!='test' else None, why='fixture current catalog' if phase!='test' else None, effort=effort,
            command='python -m unittest', timeout=5)
        def launch(*arguments, **options):
            if last_message is not None:
                extra = flow.shlex.split(options['env']['SPECKIT_INTEGRATION_CODEX_EXTRA_ARGS'])
                self.assertIn('--json', extra)
                Path(extra[extra.index('--output-last-message')+1]).write_text(last_message)
            return proc
        candidates = catalog_items if catalog_items is not None else [{'slug':'fixture-current-model','visibility':'list','supported_reasoning_levels':[]}]
        with patch.object(flow.subprocess, 'Popen', side_effect=launch), \
             patch.object(flow, 'git_snapshot', return_value={'head': 'test', 'changes': {}}), \
             patch.object(flow, 'alive_group', return_value=False), \
             patch.object(flow, 'stop_group'), \
             patch.object(flow, 'codex', return_value='/fixture-only/bin/codex'), \
             patch.object(flow, 'discover', side_effect=discovery_error, return_value=(candidates,{'provider':'fixture'})):
            return flow.execute(args)


class ManualModelSelectionTests(FlowFixture):
    def select(self, **overrides):
        values = dict(feature=self.feature_arg, task='T001', phase='implement', channel='codex-cli',
                      model='fixture-current-model', effort=None, quote='使用夹具模型', source='fixture://user')
        values.update(overrides)
        return flow.select_model(SimpleNamespace(**values))

    def test_answer_is_native_task_data_without_invalidating_approvals(self):
        self.approve_all()
        before = flow.versions(self.f)
        self.select(channel='fixture-other-tool')
        self.assertEqual(flow.versions(self.f), before)
        task = flow.tasks(self.f)['T001']
        record = flow.confirmed_model(task, 'implement', before[1], 'fixture-other-tool')
        self.assertEqual(record['source'], 'fixture://user')
        self.assertEqual(record, flow.confirmed_model(task, 'implement', before[1], 'fixture-other-tool'))
        with self.assertRaises(flow.FlowError):
            flow.confirmed_model(task, 'review', before[1], 'fixture-other-tool')

    def test_answer_clears_only_the_matching_model_question(self):
        self.approve_all()
        for key, expected in (('model-review', '等待用户'), ('other-question', '等待用户'),
                              ('model-implement-other', '等待用户'), ('model-implement', '待开发'),
                              ('model-implement.P-unavailable', '待开发')):
            flow.update_task(self.f, 'T001', 状态='等待用户', 待确认标识=key, 阻塞='等待回答')
            self.select()
            self.assertEqual(flow.tasks(self.f)['T001']['状态'], expected)

    def test_model_question_cannot_replace_an_unanswered_question(self):
        self.approve_all()
        def ask(key):
            return flow.request_decision(SimpleNamespace(feature=self.feature_arg, target='T001',
                key=key, summary='夹具问题', next='等待使用方答复', thread=''))
        with patch.object(flow.notify, 'deliver', return_value={'status':'fixture'}):
            for first, second in (('acceptance-rule', 'model-implement.P-new'),
                                  ('model-implement.P-new', 'model-review.P-new')):
                flow.update_task(self.f, 'T001', 状态='待开发')
                ask(first)
                before = (self.f/'tasks.md').read_bytes()
                with self.assertRaises(flow.FlowError): ask(second)
                self.assertEqual((self.f/'tasks.md').read_bytes(), before)
                ask(first)  # Repeating the same unresolved question remains valid.
                self.select(phase='review' if second.startswith('model-review') else 'implement')
                task = flow.tasks(self.f)['T001']
                self.assertEqual(task['状态'], '等待用户')
                self.assertEqual(task['待确认标识'], first)
                with self.assertRaises(flow.FlowError):
                    self.run_fake_test(phase='implement', record_selection=False)

    def test_changed_plan_or_entry_requires_new_answer(self):
        self.approve_all(); self.select()
        task = flow.tasks(self.f)['T001']; pv = flow.versions(self.f)[1]
        for version, channel in ((pv, 'fixture-other-tool'), ('changed-version', 'codex-cli')):
            with self.subTest(version=version, channel=channel), self.assertRaises(flow.FlowError):
                flow.confirmed_model(task, 'implement', version, channel)
        meta, body = flow.document(self.f/'plan.md')
        self.write_doc('plan.md', meta, body+'新范围\n')
        self.approve('plan')
        with self.assertRaises(flow.FlowError):
            self.run_fake_test(phase='implement', record_selection=False)

    def test_missing_or_mismatched_answer_never_discovers_or_launches(self):
        self.approve_all()
        with patch.object(flow, 'discover') as discover, patch.object(flow.subprocess, 'Popen') as launch:
            with self.assertRaises(flow.FlowError):
                self.run_fake_test(phase='implement', record_selection=False)
            discover.assert_not_called(); launch.assert_not_called()
        self.select()
        for overrides in ({'selected_model':'fixture-other-model'}, {'effort':'low'}):
            with self.subTest(overrides=overrides), self.assertRaises(flow.FlowError):
                self.run_fake_test(phase='implement', record_selection=False, **overrides)
        self.assertEqual(flow.records(self.f), [])

    def test_run_uses_saved_answer_when_parameters_are_omitted(self):
        self.approve_all(); self.select()
        result = self.run_fake_test(phase='implement', record_selection=False, selected_model=None)
        self.assertEqual(result['model'], 'fixture-current-model')
        self.assertEqual(result['model_selection']['quote'], '使用夹具模型')

    def test_selection_requires_real_answer_fields_and_a_settled_task(self):
        self.approve_all()
        for overrides in ({'source':''}, {'quote':' '}, {'channel':''}, {'effort':''}):
            with self.subTest(overrides=overrides), self.assertRaises(flow.FlowError):
                self.select(**overrides)
        self.evidence(outcome='pending')
        with self.assertRaises(flow.FlowError): self.select()

    def test_cli_records_answer_without_launching_a_model(self):
        self.approve_all()
        with patch.object(sys, 'argv', ['flow.py', 'select-model', self.feature_arg, 'T001',
                '--phase', 'review', '--channel', 'fixture-other-tool', '--model', 'fixture-model',
                '--quote', '指定夹具模型', '--source', 'fixture://user']), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(flow.main(), 0)
        self.assertEqual(json.loads(output.getvalue())['phase'], 'review')


class ModelObservationTests(FlowFixture):
    def report(self, since=None, until=None):
        return flow.model_report(SimpleNamespace(since=since, until=until))

    def test_completed_model_response_and_review_rejection_are_separate(self):
        output = {'exit_code': 0, 'stderr': '', 'stdout': json.dumps({
            'approved': False, 'findings': [], 'summary': 'fixture review blocker'})}
        result = self.run_fake_test(phase='review', output=output)
        record = flow.records(self.f)[0]
        self.assertEqual(result['outcome'], 'failed')
        self.assertEqual(record['model_observation']['call_status'], 'succeeded')
        group = self.report()['groups'][0]
        self.assertEqual(group['task_outcomes'], {'failed': 1})
        self.assertEqual(group['call_success_rate']['numerator'], 1)
        self.assertEqual(group['provider'], 'fixture')
        self.assertEqual(group['execution_duration_samples'], 1)

    def test_backend_test_failures_are_excluded_from_model_report(self):
        self.run_fake_test(returncode=1, output={
            'exit_code': 1, 'stdout': '', 'stderr': 'unexpected status 401 Unauthorized'})
        self.assertNotIn('model_observation', flow.records(self.f)[0])
        self.assertEqual(self.report()['groups'], [])

    def test_agent_stdout_is_not_used_to_diagnose_model_availability(self):
        self.run_fake_test(phase='implement', returncode=1, native_status='failed',
                           output={'exit_code': 1, 'stdout': 'business model_not_found', 'stderr': ''})
        self.assertEqual(flow.records(self.f)[0]['model_observation']['call_status'], 'unknown')

    def test_unstructured_launcher_stderr_keeps_call_unknown(self):
        self.run_fake_test(phase='implement', stdout='not json', returncode=1,
                           stderr='ERROR: unexpected status code: 401 Unauthorized')
        observation = flow.records(self.f)[0]['model_observation']
        self.assertEqual(observation['failure_category'], 'unknown')
        self.assertEqual(observation['call_status'], 'unknown')

    def test_timeout_keeps_call_result_unknown(self):
        self.run_fake_test(phase='implement', communicate_error=flow.subprocess.TimeoutExpired('fixture', 5))
        observation = flow.records(self.f)[0]['model_observation']
        self.assertEqual(observation['failure_category'], 'timeout')
        self.assertEqual(observation['call_status'], 'unknown')

    def test_review_rejection_preserves_successful_model_call(self):
        verdict = json.dumps({'approved': False, 'findings': [
            {'severity': 'high', 'blocking': True, 'message': 'fixture defect'}],
            'summary': 'fixture review found a defect'})
        result = self.run_fake_test(phase='review', output={
            'exit_code': 0, 'stdout': verdict, 'stderr': ''})
        self.assertEqual(result['outcome'], 'failed')
        self.assertEqual(result['model_observation']['call_status'], 'succeeded')

    def test_model_failure_diagnostics_are_recorded_without_copying_raw_error(self):
        result = self.run_fake_test(phase='implement', native_status='failed', returncode=1,
            output={'exit_code': 1, 'stdout': json.dumps({'type': 'turn.failed',
                    'error': {'message': 'invalid_api_key fixture-secret'}}), 'stderr': ''})
        self.assertEqual(result['model_observation']['failure_category'], 'authentication')
        self.assertEqual(result['model_observation']['call_status'], 'failed')
        self.assertNotIn('fixture-secret', json.dumps(result['model_observation']))

    def test_interruption_and_tool_logs_cannot_mark_model_unavailable(self):
        for stopped in ({'exit_code': 130, 'interrupted': True},
                        {'exit_code': -1, 'timed_out': True}, {'exit_code': 1}):
            with self.subTest(stopped=stopped):
                self.root.joinpath('specs/001-contract/evidence').mkdir(exist_ok=True)
                result = self.run_fake_test(phase='implement', native_status='failed', returncode=1,
                    output={**stopped, 'stdout': json.dumps({'type': 'item.completed', 'item': {
                        'type': 'command_execution', 'aggregated_output': 'invalid_api_key'}}),
                        'stderr': 'business tool invalid_api_key'})
                self.assertEqual(result['model_observation']['call_status'], 'unknown')
                path = next((self.f/'evidence').glob('*/result.json'))
                path.unlink()

    def test_json_event_capture_uses_last_message_for_review(self):
        verdict = json.dumps({'approved': True, 'findings': [], 'summary': 'fixture approved'})
        result = self.run_fake_test(phase='review', last_message=verdict,
            output={'exit_code': 0, 'stdout': '{"type":"thread.started"}\n{truncated',
                    'stdout_truncated': True})
        self.assertTrue(result['review_approved'])
        self.assertEqual(result['outcome'], 'passed')

    def test_malformed_reasoning_directory_is_recorded_as_preflight_failure(self):
        for levels in (None, {}, [None], [{'wrong': 'low'}]):
            with self.subTest(levels=levels):
                with self.assertRaises(flow.FlowError):
                    self.run_fake_test(phase='implement', catalog_items=[{
                        'slug': 'fixture-current-model', 'visibility': 'list',
                        'supported_reasoning_levels': levels}])
        checks = [json.loads(path.read_text()) for path in (self.f/'evidence').glob('*/model-check.json')]
        self.assertEqual(len(checks), 4)
        self.assertEqual(flow.records(self.f), [])
        self.assertTrue(all(row['model_observation']['failure_category']=='catalog' for row in checks))

    def test_catalog_and_selection_failures_leave_evidence_without_task_execution(self):
        cases = (
            ({'discovery_error': flow.FlowError('fixture catalog unavailable')}, 'catalog'),
            ({'selected_model': 'fixture-missing-model'}, 'selection'),
            ({'effort': 'fixture-unsupported-effort'}, 'selection'),
        )
        for arguments, expected in cases:
            with self.subTest(expected=expected, arguments=arguments):
                self.approve_all()
                flow.select_model(SimpleNamespace(feature=self.feature_arg, task='T001', phase='implement',
                    channel='codex-cli', model=arguments.get('selected_model', 'fixture-current-model'),
                    effort=arguments.get('effort'), quote='使用夹具指定模型', source='fixture://user-model-answer'))
                before = (self.f/'tasks.md').read_bytes()
                with self.assertRaises(flow.FlowError):
                    self.run_fake_test(phase='implement', record_selection=False, **arguments)
                self.assertEqual(flow.records(self.f), [])
                self.assertEqual((self.f/'tasks.md').read_bytes(), before)
        checks = list((self.f/'evidence').glob('*/model-check.json'))
        self.assertEqual(len(checks), 3)
        group = self.report()['groups']
        self.assertEqual(sum(item['calls']['not_started'] for item in group), 3)
        self.assertTrue(all(item['call_success_rate']['value'] is None for item in group))
        self.assertEqual(sum(item['preflight_duration_samples'] for item in group), 3)

    def test_legacy_unknowns_and_partial_records_do_not_inflate_success_rate(self):
        self.evidence(phase='implement', model='fixture-model', execution_channel='codex-cli',
                      finished_at='2026-11-10T00:00:03+00:00')
        self.evidence(phase='implement', model='fixture-model', execution_channel='codex-cli',
                      model_observation=flow.model_observation(response_received=True, elapsed=2))
        self.evidence(phase='implement', model='fixture-model', execution_channel='codex-cli',
                      outcome='pending', progress=False)
        group = self.report()['groups'][0]
        self.assertEqual(group['calls'], {'succeeded': 1, 'failed': 0, 'unknown': 2, 'not_started': 0})
        self.assertEqual(group['call_success_rate']['denominator'], 1)
        self.assertEqual(group['execution_duration_samples'], 2)
        self.assertEqual(group['actual_model_unknown'], 3)

    def test_report_groups_by_channel_provider_phase_and_effort(self):
        for channel, provider, phase, effort in (
            ('codex-cli', 'fixture-one', 'implement', 'low'),
            ('native-codex-subagent', 'fixture-one', 'implement', 'low'),
            ('codex-cli', 'fixture-two', 'implement', 'low'),
            ('codex-cli', 'fixture-one', 'review', 'low'),
            ('codex-cli', 'fixture-one', 'implement', 'high'),
        ):
            self.evidence(phase=phase, execution_channel=channel, model='fixture-model',
                          catalog={'provider': provider}, reasoning_effort=effort)
        self.assertEqual(len(self.report()['groups']), 5)

    def test_invalid_record_is_reported_without_partial_group_mutation(self):
        self.evidence(phase='implement', model='fixture-model', outcome=['invalid'])
        self.evidence(phase='implement', model='fixture-model')
        corrupt = self.f/'evidence/corrupt/result.json'
        corrupt.parent.mkdir()
        corrupt.write_text('{')
        report = self.report()
        self.assertEqual(report['groups'][0]['observations'], 1)
        self.assertEqual(len(report['unreadable_records']), 2)

    def test_report_cli_uses_half_open_timezone_aware_window_without_writes(self):
        for second in (1, 2, 3):
            self.evidence(phase='implement', started_at=f'2026-11-10T00:00:0{second}+00:00')
        before = {str(path): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        argv = ['flow.py', 'model-report', '--since', '2026-11-10T08:00:02+08:00',
                '--until', '2026-11-10T08:00:03+08:00']
        with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(flow.main(), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report['groups'][0]['observations'], 1)
        self.assertTrue(report['sources'][0]['path'].endswith('attempt-002/result.json'))
        after = {str(path): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        self.assertEqual(before, after)
        for since, until in (('2026-11-10', None), ('bad', None),
                             ('2026-11-11T00:00:00Z', '2026-11-10T00:00:00Z')):
            with self.assertRaises(flow.FlowError):
                self.report(since, until)


class ModelDiagnosticTests(unittest.TestCase):
    def test_failure_signatures_and_success_precedence(self):
        for diagnostic, expected in (
            ('invalid_api_key', 'authentication'), ('rate_limit_exceeded', 'rate_limit'),
            ('model_not_found', 'model_unavailable'), ('tools are not supported', 'tool_compatibility'),
            ('error sending request for url', 'connection'), ('generic task failure', 'unknown'),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.assertEqual(flow.model_observation(diagnostic)['failure_category'], expected)
                self.assertEqual(flow.model_observation(diagnostic, response_received=True)['call_status'], 'succeeded')


class TaskFormatTests(FlowFixture):
    def test_duplicate_task_field_is_rejected(self):
        path = self.f / 'tasks.md'
        text = path.read_text()
        path.write_text(text.replace('  - 状态：待开发\n', '  - 状态：等待用户\n  - 状态：待开发\n'))
        with self.assertRaisesRegex(flow.FlowError, 'T001 字段重复：状态'):
            flow.tasks(self.f)

    def test_valid_native_tasks_keep_dependency_and_completed_state(self):
        self.write_tasks(self.task(status='已完成'),
                         self.task('T002', dependencies=['T001'], scope=['src/two.py']))
        parsed = flow.tasks(self.f)
        self.assertEqual(set(parsed), {'T001', 'T002'})
        self.assertTrue(parsed['T001']['checked'])
        self.assertEqual(parsed['T002']['依赖'], ['T001'])
        flow.validate(self.f)

    def test_duplicate_ids_are_rejected(self):
        self.write_tasks(self.task(), self.task())
        with self.assertRaises(flow.FlowError):
            flow.tasks(self.f)

    def test_missing_field_is_rejected(self):
        path = self.f / 'tasks.md'
        path.write_text(path.read_text().replace('  - 验证命令：["python -m unittest"]\n', ''))
        with self.assertRaises(flow.FlowError):
            flow.tasks(self.f)

    def test_array_fields_reject_wrong_shape_and_non_strings(self):
        for field in ('范围', '依赖', '类型', '验证命令', '证据'):
            for bad in ('not-json', '{}', '[1]', 'null'):
                with self.subTest(field=field, value=bad):
                    self.write_tasks(self.task())
                    path = self.f / 'tasks.md'
                    lines = path.read_text().splitlines()
                    path.write_text('\n'.join(
                        f'  - {field}：{bad}' if line.startswith(f'  - {field}：') else line
                        for line in lines) + '\n')
                    with self.assertRaises(flow.FlowError):
                        flow.tasks(self.f)

    def test_checkbox_and_status_must_agree(self):
        for status, replacement in (('待开发', '- [x] T001'), ('已完成', '- [ ] T001')):
            with self.subTest(status=status):
                self.write_tasks(self.task(status=status))
                path = self.f / 'tasks.md'
                text = path.read_text()
                path.write_text(text.replace('- [x] T001' if status == '已完成' else '- [ ] T001', replacement))
                with self.assertRaises(flow.FlowError):
                    flow.tasks(self.f)

    def test_invalid_status_and_independent_check_are_rejected(self):
        for field, bad in (('状态', '差不多完成'), ('独立检查', 'maybe')):
            with self.subTest(field=field):
                task = self.task()
                task[field] = bad
                self.write_tasks(task)
                with self.assertRaises(flow.FlowError):
                    flow.tasks(self.f)

    def test_dependencies_reject_missing_self_and_cycles(self):
        cases = [
            [self.task(dependencies=['T404'])],
            [self.task(dependencies=['T001'])],
            [self.task(dependencies=['T002']), self.task('T002', dependencies=['T001'])],
            [self.task(dependencies=['T002']), self.task('T002', dependencies=['T003']),
             self.task('T003', dependencies=['T001'])],
        ]
        for items in cases:
            with self.subTest(edges=[(t['id'], t['依赖']) for t in items]):
                self.write_tasks(*items)
                with self.assertRaises(flow.FlowError):
                    flow.tasks(self.f)

    def test_malformed_task_is_not_silently_dropped_beside_valid_task(self):
        # Losing one bad heading must not make an incomplete plan look valid.
        self.write_tasks(self.task(), self.task('T002'))
        path = self.f / 'tasks.md'
        path.write_text(path.read_text().replace('- [ ] T002 ', '- [ ] Tbad '))
        with self.assertRaises(flow.FlowError):
            flow.validate(self.f)

    def test_unconfigured_repo_and_scope_escape_are_rejected(self):
        for field, value in (('仓库', 'real-project'), ('范围', ['../outside.py'])):
            with self.subTest(field=field):
                task = self.task()
                task[field] = value
                self.write_tasks(task)
                with self.assertRaises(flow.FlowError):
                    flow.validate(self.f)


class ApprovalTests(FlowFixture):
    def test_plan_rejects_invalid_api_metadata_without_recording_approval(self):
        self.approve('review')
        self.write_tasks(self.task(kinds=['联调', '总体验证']))
        api = {'confirmed': True, 'needed': True, 'mock': False, 'real_ready': True,
               'base_url': 'https://example.invalid', 'openapi': 'fixture:openapi.yaml'}
        path = self.f / 'plan.md'
        for value, error in (
            (None, '实施前需确认 mock/真实接口情况'),
            ({**api, 'openapi': [None]}, '缺少有效的仓库 OpenAPI 来源'),
            ({**api, 'openapi': ' '}, '缺少有效的仓库 OpenAPI 来源'),
            ({**api, 'base_url': ' '}, '真实接口可用但缺少接口地址'),
            ({**api, 'base_url': True}, '真实接口可用但缺少接口地址'),
        ):
            with self.subTest(api=value):
                self.edit_meta('plan.md', api=value)
                original = path.read_text()
                with self.assertRaisesRegex(flow.FlowError, error):
                    self.approve('plan')
                self.assertEqual(path.read_text(), original)
        for sources in (api['openapi'], [api['openapi']]):
            with self.subTest(sources=sources):
                self.edit_meta('plan.md', api={**api, 'openapi': sources})
                self.approve('plan')
                flow.validate(self.f, execution=True)

    def test_review_rejects_invalid_spec_metadata_without_recording_approval(self):
        path = self.f / 'spec.md'
        original = path.read_text()
        for field, value, error in (
            ('sources', [' '], '至少需要当前需求文档来源'),
            ('sources', [None], '至少需要当前需求文档来源'),
            ('repositories', [['fixture']], '需求仓库缺失或不在团队清单'),
            ('ui', None, '评审前需确认是否补 UI'),
        ):
            with self.subTest(field=field, value=value):
                path.write_text(original)
                self.edit_meta('spec.md', **{field: value})
                invalid = path.read_text()
                with self.assertRaisesRegex(flow.FlowError, error):
                    self.approve('review')
                self.assertEqual(path.read_text(), invalid)

    def test_review_can_be_confirmed_before_plan_or_tasks_exist(self):
        (self.f / 'plan.md').unlink()
        (self.f / 'tasks.md').unlink()
        result = self.approve('review')
        spec, _ = flow.document(self.f / 'spec.md')
        self.assertEqual(spec['review_approval']['version'], flow.spec_version(self.f))
        self.assertEqual(result['version'], spec['review_approval']['version'])
        self.assertFalse((self.f / 'plan.md').exists())
        self.assertFalse((self.f / 'tasks.md').exists())

    def test_plan_requires_prior_review(self):
        with self.assertRaises(flow.FlowError):
            self.approve('plan')
        self.approve_all()

    def test_progress_updates_preserve_approval_and_round_trip(self):
        self.approve_all()
        original = flow.versions(self.f)
        for status in ('开发中', '测试中', '异常', '等待用户', '等待接口', '已完成'):
            with self.subTest(status=status):
                flow.update_task(self.f, 'T001', 状态=status, 下一步='继续核对',
                                 阻塞='已有依据', 证据=['evidence/local.json'], 最近执行='run-fixture')
                parsed = flow.tasks(self.f)['T001']
                self.assertEqual(parsed['状态'], status)
                self.assertEqual(parsed['checked'], status == '已完成')
                self.assertEqual(parsed['证据'], ['evidence/local.json'])
                self.assertEqual(flow.versions(self.f), original)
                flow.validate(self.f, execution=True)

    def test_cli_note_changes_status_without_invalidating_plan(self):
        self.approve_all()
        original = flow.versions(self.f)
        argv = ['flow.py', 'note', self.feature_arg, 'T001', '--status', '开发中',
                '--next', '编写实现', '--reason', '无']
        with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(flow.main(), 0)
        self.assertEqual(flow.tasks(self.f)['T001']['状态'], '开发中')
        self.assertEqual(flow.versions(self.f), original)
        flow.validate(self.f, execution=True)

    def test_scope_change_invalidates_plan_but_review_can_be_reused(self):
        self.approve_all()
        previous = flow.versions(self.f)
        self.write_tasks(self.task(scope=['src/one.py', 'src/two.py']))
        current = flow.versions(self.f)
        self.assertEqual(current[0], previous[0])
        self.assertNotEqual(current[1], previous[1])
        with self.assertRaises(flow.FlowError):
            flow.validate(self.f, execution=True)
        self.approve('plan')
        flow.validate(self.f, execution=True)

    def test_spec_content_change_invalidates_review_and_plan(self):
        self.approve_all()
        with (self.f / 'spec.md').open('a') as handle:
            handle.write('\n新增验收：必须覆盖额外边界。\n')
        with self.assertRaises(flow.FlowError):
            flow.validate(self.f, execution=True)
        with self.assertRaises(flow.FlowError):
            self.approve('plan')


class DeliveryTests(FlowFixture):
    def setup_delivery(self, risk='标准', *, independent=False, kinds=('研发','总体验证'), real_branches=False, **extra):
        # Synthetic delivery cases have no origin. BranchTests uses real repositories.
        if not real_branches:
            self.enterContext(patch.object(flow.branches, 'ensure', return_value={}))
        self.edit_meta('spec.md', delivery=1)
        self.write_tasks(self.task(independent=independent, kinds=kinds))
        fields = {'允许改变':'只调整提示文案', '必须保持':'保留原有跳转目标', '依据':'原入口和当前需求',
                  '验收标准':'新文案可见', '停止条件':'跳转规则需要变化',
                  '风险':risk, '风险依据':'仅局部展示', '风险因素':'[]', '经验标签':'["局部展示"]'}
        fields.update(extra)
        with (self.f/'tasks.md').open('a') as stream:
            for k,v in fields.items():
                stream.write(f'  - {k}：{v}\n')

    def accepted(self):
        return flow.completed(SimpleNamespace(feature=self.feature_arg,task='T001',
            acceptance='用例1核对新文案',preserved='用例2核对跳转目标'))

    def test_combined_only_light_and_real_answer(self):
        self.setup_delivery('标准')
        with self.assertRaises(flow.FlowError):
            self.approve('combined')
        self.assertNotIn('review_approval', flow.document(self.f/'spec.md')[0])
        self.setup_delivery('轻量')
        with self.assertRaises(flow.FlowError):
            flow.approval(SimpleNamespace(feature=self.feature_arg,node='combined',quote=' ',source='ui'))
        self.approve('combined')
        flow.validate(self.f, True)
        self.edit_meta('plan.md', api={'confirmed':True,'needed':True,'mock':False,
                       'openapi':['example'],'real_ready':False})
        self.setup_delivery('轻量', kinds=['联调','总体验证'])
        with self.assertRaisesRegex(flow.FlowError, '轻量'):
            self.approve('combined')

    def test_combined_keeps_other_unanswered_decisions(self):
        self.setup_delivery('轻量')
        self.edit_meta('spec.md',pending_decisions={'combined':{}, 'ui':{'question':'fixture'}})
        before = (self.f/'spec.md').read_bytes()
        with self.assertRaisesRegex(flow.FlowError, '其他待确认'):
            self.approve('combined')
        self.assertEqual((self.f/'spec.md').read_bytes(),before)
        self.assertNotIn('plan_approval',flow.document(self.f/'plan.md')[0])

    def test_aggregate_cannot_mix_commands_from_different_feature_versions(self):
        self.setup_delivery('标准')
        path = self.f/'tasks.md'
        path.write_text(path.read_text().replace('["python -m unittest"]','["a","b"]'))
        self.approve_all()
        self.evidence(command='a',feature_context='old',after_feature_context='old')
        self.evidence(command='b')
        self.accepted()
        with self.assertRaisesRegex(flow.FlowError, '总体验证'):
            self.complete(None)
        self.evidence(command='a')
        self.complete(None)

    def test_risk_cannot_skip_review_or_omit_boundaries(self):
        for args in ({'risk':'严格'}, {'风险因素':'["公共包"]'}, {'风险因素':'"权限"'},
                     {'风险因素':'["未知风险"]'}, {'必须保持':'待定'}, {'依据':'<原始依据>'}):
            with self.subTest(args=args):
                self.setup_delivery(**args)
                with self.assertRaises(flow.FlowError):
                    flow.validate(self.f)
        self.setup_delivery('严格', independent=True, 风险因素='["权限"]')
        self.approve_all()
        self.setup_delivery('严格', independent=True, 风险因素='["权限"]', 必须保持='保留授权范围')
        with self.assertRaisesRegex(flow.FlowError,'计划未确认'):
            flow.validate(self.f, True)

    def test_cross_repository_requires_strict(self):
        self.setup_delivery()
        self.edit_meta('spec.md',repositories=['fixture','second'])
        (self.root/'.specify/flow.local.yml').write_text(yaml.safe_dump({
            'repositories':{'fixture':str(self.repo),'second':str(self.repo)}}))
        with self.assertRaisesRegex(flow.FlowError,'严格'):
            flow.validate(self.f)

    def test_task_and_parent_need_every_command_and_owner_acceptance(self):
        self.setup_delivery('轻量')
        path = self.f/'tasks.md'
        path.write_text(path.read_text().replace('["python -m unittest"]','["test-one","test-two"]'))
        self.approve('combined')
        self.evidence(command='test-one')
        with self.assertRaisesRegex(flow.FlowError,'test-two'):
            self.accepted()
        self.evidence(command='test-two')
        with self.assertRaisesRegex(flow.FlowError,'preserved'):
            self.complete()
        self.accepted()
        self.complete(None)
        self.evidence(command='test-one',outcome='failed')
        self.evidence(command='test-two')
        with self.assertRaisesRegex(flow.FlowError,'test-one'):
            self.complete(None)

    def test_new_review_requires_preservation_and_parent_rechecks_it(self):
        self.setup_delivery('严格', independent=True)
        self.run_fake_test()
        verdict = dict(approved=True, summary='checked',findings=[])
        result = self.run_fake_test(phase='review',last_message=json.dumps(verdict))
        self.assertEqual(result['outcome'],'failed')
        verdict['preservation']='checked navigation in fixture'
        result = self.run_fake_test(phase='review',last_message=json.dumps(verdict))
        self.assertEqual(result['outcome'],'passed')
        self.accepted()
        self.complete(None)
        self.evidence(phase='review',started_at='2099-01-01T00:00:00Z',review_approved=True)
        with self.assertRaisesRegex(flow.FlowError,'独立检查'):
            self.complete(None)

    def test_incremental_review_is_a_hint_not_a_pass(self):
        self.setup_delivery('标准', independent=True, kinds=['研发'])
        result = self.run_fake_test(phase='review',last_message=json.dumps({
            'approved':True,'summary':'checked','findings':[],'preservation':'checked target'}))
        self.assertEqual(result['review_scope']['mode'],'full')
        (self.repo/'src/one.py').write_text('value = 9')
        task=flow.tasks(self.f)['T001']
        history=flow.records(self.f)
        self.assertFalse(flow.delivery.verification(task,history,
                         flow.context_version(self.f,self.repo,task))['review_current'])
        _,plan,_,_,_,pv=flow.validate(self.f,True)
        context=flow.dispatch_context(self.f,task,'review',self.repo,plan,pv,history)
        self.assertEqual(context['review_scope']['changed_files'],['src/one.py'])
        self.assertEqual(context['review_scope']['previous'],result['attempt_id'])
        for phase in ('implement', 'review'):
            with self.subTest(phase=phase):
                prompt = flow.phase_prompt(self.f, task, phase, 'T001', context)
                self.assertIn('按验收标准逐项核对必须保持的行为', prompt)
                self.assertIn('记录核验步骤、实际结果和证据位置', prompt)
        for changes in ({'风险':'轻量'},{'类型':['总体验证']}):
            self.assertEqual(flow.dispatch_context(self.f,{**task,**changes},'review',
                             self.repo,plan,pv,history)['review_scope']['mode'],'full')
        plan['api']['base_url']='changed'
        self.assertEqual(flow.dispatch_context(self.f,task,'review',self.repo,plan,pv,
                         history)['review_scope']['mode'],'full')

    def test_strict_repair_rechecks_blockers_without_reusing_approval(self):
        self.setup_delivery('严格', independent=True, kinds=['研发'])
        verdict = dict(approved=False, coverage_complete=True, summary='checked all entries',
                       preservation='verified previous target', findings=[
                           dict(severity='high', blocking=True, message='incorrect target')])
        first = self.run_fake_test(phase='review', last_message=json.dumps(verdict))
        self.assertEqual(first['review_scope']['mode'], 'full')
        self.assertEqual(first['outcome'], 'failed')
        self.assertFalse(first['review_approved'])
        (self.repo/'src/one.py').write_text('value = 42')
        self.run_fake_test()
        with self.assertRaisesRegex(flow.FlowError, '独立检查'):
            self.accepted()
        second = self.run_fake_test(phase='review', last_message=json.dumps(
            dict(verdict, approved=True, findings=[], summary='rechecked previous target')))
        self.assertEqual(second['review_scope'], dict(mode='incremental', previous=first['attempt_id'],
                         changed_files=['src/one.py'], previous_approved=False))
        self.assertEqual(second['outcome'], 'passed')
        self.accepted()

    def test_only_complete_stable_reviews_can_guide_a_repair(self):
        task = dict(self.task(kinds=['研发']), 风险='严格')
        old = {'src/one.py':'old', 'src/two.py':'shared'}
        new = dict(old, **{'src/one.py':'new'})
        prior = self.evidence(phase='review', review_files=old, review_base='base')
        verdict = dict(approved=False, coverage_complete=True, summary='checked both paths',
                       preservation='checked target', findings=[
                           dict(severity='high', blocking=True, message='wrong link')])
        def scope(row, files=new, definition=task):
            return flow.delivery.review_scope(definition, [row], files, 'base')['mode']
        for changes in (dict(coverage_complete=False), dict(approved=True), dict(preservation=''),
                        dict(findings=[]), dict(findings=[dict(severity='high', blocking=True)]),
                        dict(findings=[dict(severity='invalid', blocking=True, message='bad')])):
            with self.subTest(changes=changes):
                row = dict(prior, summary=json.dumps(dict(verdict, **changes)))
                flow.record_review(row, task, row['summary'])
                self.assertEqual(scope(row), 'full')
        truncated = dict(prior, summary='truncated')
        flow.record_review(truncated, task, json.dumps(verdict))
        self.assertEqual(scope(truncated), 'full')
        legacy = dict(prior, summary=json.dumps({k:v for k,v in verdict.items() if k != 'coverage_complete'}))
        flow.record_review(legacy, task, legacy['summary'])
        self.assertEqual(scope(legacy), 'full')
        row = dict(prior, summary=json.dumps(verdict))
        flow.record_review(row, task, row['summary'])
        self.assertEqual(scope(row), 'incremental')
        for changes in (dict(outcome='unknown'), dict(after_context='different'),
                        dict(review_base='different'), dict(review_files=None)):
            self.assertEqual(scope(dict(row, **changes)), 'full')
        for files in (old, {'src/one.py':'new'}, dict(new, extra='added'),
                      dict(new, **{'src/two.py':'changed'}), dict(new, **{'src/one.py':'missing'})):
            self.assertEqual(scope(row, files), 'full')
        self.assertEqual(scope(row, definition=dict(task, 类型=['总体验证'])), 'full')
        self.assertEqual(scope(row, definition=dict(task, 风险='标准')), 'incremental')
        newer = dict(row, outcome='unknown')
        self.assertEqual(flow.delivery.review_scope(task, [row, newer], new, 'base')['mode'], 'full')
        self.assertFalse(flow.review_ok(dict(verdict, approved=True, findings=[], coverage_complete=False)))

    def test_compact_handoff_and_incremental_prompt_keep_evidence_references(self):
        self.setup_delivery('严格', independent=True, kinds=['研发'])
        self.approve_all()
        prior = self.evidence(phase='implement', summary=json.dumps(dict(
            status='delivered', summary='verified target ' + 'x'*900 + 'tail marker')))
        self.evidence(phase='review', review_approved=True, preservation='checked target',
                      review_files={'src/one.py':'old'}, review_base='placeholder')
        _,plan,ts,_,_,pv=flow.validate(self.f,True)
        task = ts['T001']
        history = flow.records(self.f)
        context = flow.dispatch_context(self.f,task,'review',self.repo,plan,pv,history)
        history[-1]['review_base'] = context['review_base']
        context = flow.dispatch_context(self.f,task,'review',self.repo,plan,pv,history)
        task['验证范围'] = {'check one': {'fixture': ['large/verification/dependency']}}
        prompt = flow.phase_prompt(self.f,task,'review','T001',context)
        for term in ('verified target', '已截断', prior['attempt_id'], '逐项验证阻塞问题',
                     'coverage_complete', 'evidence/attempt-002/result.json', 'src/one.py'):
            self.assertIn(term, prompt)
        for term in ('tail marker', context['review_files']['src/one.py'], 'git_before', 'large/verification/dependency'):
            self.assertNotIn(term, prompt)
        implementation = flow.phase_prompt(self.f, task, 'implement', 'T001', context)
        self.assertIn('主负责人统一执行', implementation)
        self.assertNotIn('large/verification/dependency', implementation)
        self.assertNotIn('python -m unittest', implementation)

    def test_batch_selection_all_or_none_and_heading(self):
        self.write_tasks(self.task(),self.task('T002'))
        path=self.f/'tasks.md'
        path.write_text(path.read_text().replace('- [ ] T002','## Next\n- [ ] T002'))
        self.approve_all()
        args=SimpleNamespace(feature=self.feature_arg,task='T001',phase='implement',
             model='fixture',effort=None,channel='fixture',quote='两项实现和首项检查使用同一模型',
             source='fixture',also=['T001:review','T099:implement'])
        before=path.read_bytes()
        with self.assertRaises(flow.FlowError):
            flow.select_model(args)
        self.assertEqual(path.read_bytes(),before)
        args.also[-1]='T002:implement'
        flow.select_model(args)
        ts=flow.validate(self.f,True)[2]
        self.assertEqual(set(flow.model_selections(ts['T001'])),{'implement','review'})
        self.assertEqual(set(flow.model_selections(ts['T002'])),{'implement'})
        self.assertLess(path.read_text().index('模型选择'),path.read_text().index('## Next'))

    def test_only_matching_confirmed_local_lessons_enter_prompts(self):
        self.setup_delivery()
        source=self.root/'specs/old/evidence'
        source.mkdir(parents=True)
        (source/'proof.md').write_text('fixture')
        note=dict(repository='fixture',tag='局部展示',lesson='检查原跳转',approved=True,
                  quote='同意复用',source='fixture',evidence='evidence/proof.md')
        flow.put(source/'lessons.json',[note,*[{**note,**x} for x in (
            {'tag':'其他'},{'approved':False},{'quote':''},{'repository':'other'},
            {'evidence':'../001-contract/tasks.md'},{'evidence':'evidence/missing.md'})]])
        _,plan,ts,_,_,pv=flow.validate(self.f)
        task=ts['T001']
        for phase in ('implement','review'):
            context=flow.dispatch_context(self.f,task,phase,self.repo,plan,pv,[])
            self.assertEqual(len(context['lessons']),1)
            prompt=flow.phase_prompt(self.f,task,phase,'T001',context)
            self.assertIn('检查原跳转',prompt)
            self.assertIn('保留原有跳转目标',prompt)
            self.assertNotIn('同意复用',prompt)

    def test_report_preserves_unknowns_filters_window_and_counts_actual_findings(self):
        self.evidence(phase='review',review_approved=False,summary=json.dumps({
            'approved':False,'findings':[{'blocking':True,'message':'fixture issue'}]}))
        source=self.f/'evidence'
        row=dict(task_id='T001',at='2026-11-10T00:00:00Z',first_accepted=False,
                 user_corrections=2,human_minutes=10,baseline_minutes=20,
                 evidence='evidence/attempt-001/result.json')
        flow.put(source/'feedback.json',[row,{**row,'at':'2026-11-11T00:00:00Z'}])
        args=SimpleNamespace(since='2026-11-10T00:00:00Z',until='2026-11-11T00:00:00Z')
        result=flow.model_report(args)
        self.assertEqual(result['reviews_with_blockers'],{'numerator':1,'denominator':1})
        metrics=result['feedback']['metrics']
        self.assertEqual(metrics['user_corrections'],{'total':2,'samples':1})
        self.assertIsNone(metrics['net_minutes']['total'])
        self.assertIsNone(metrics['unrequested_changes']['total'])
        self.assertEqual(metrics['first_accepted']['total'],0)
        flow.put(source/'feedback.json',[{**row,'baseline_source':'fixture baseline'},row])
        feedback=flow.model_report(args)['feedback']
        self.assertEqual(feedback['metrics']['net_minutes'],{'total':10,'samples':1})
        self.assertEqual(len(feedback['invalid']),1)


class CompletionTests(FlowFixture):
    def test_current_passing_test_can_complete_task_and_parent(self):
        self.approve_all()
        self.evidence()
        self.complete()
        self.assertTrue(flow.tasks(self.f)['T001']['checked'])
        self.complete(task=None)
        spec, _ = flow.document(self.f / 'spec.md')
        self.assertEqual(spec['development_status'], '已完成')
        self.assertEqual(spec['final_verification']['tasks'], ['T001'])
        flow.validate(self.f, execution=True)

    def test_code_change_makes_prior_passing_test_stale(self):
        self.approve_all()
        self.evidence()
        (self.repo / 'src/one.py').write_text('value = 99\n')
        with self.assertRaises(flow.FlowError):
            self.complete()
        self.assertFalse(flow.tasks(self.f)['T001']['checked'])
        self.evidence()
        self.complete()

    def test_test_that_changed_code_is_not_current_passing_evidence(self):
        self.approve_all()
        self.evidence(after_context='different-code-after-test')
        with self.assertRaises(flow.FlowError):
            self.complete()

    def test_implementation_success_is_not_test_success(self):
        self.approve_all()
        self.evidence(phase='implement')
        with self.assertRaises(flow.FlowError):
            self.complete()

    def test_later_failed_or_unknown_execution_blocks_old_success(self):
        self.approve_all()
        self.evidence()
        latest = self.evidence(outcome='failed', progress=False)
        path = self.f / 'evidence' / latest['attempt_id'] / 'result.json'
        for outcome in ('failed', 'unknown', 'pending'):
            with self.subTest(outcome=outcome):
                latest['outcome'] = outcome
                path.write_text(json.dumps(latest))
                with self.assertRaises(flow.FlowError):
                    self.complete()
                self.assertFalse(flow.tasks(self.f)['T001']['checked'])

    def test_independent_review_requires_current_explicit_approval(self):
        self.write_tasks(self.task(independent=True))
        self.approve_all()
        self.evidence()
        self.evidence(phase='review', review_approved=False)
        with self.assertRaises(flow.FlowError):
            self.complete()
        self.evidence(phase='review', review_approved=True)
        self.complete()

    def test_parent_requires_all_tasks_and_final_verification_role(self):
        self.write_tasks(self.task(kinds=['实现']))
        self.approve_all()
        self.evidence()
        with self.assertRaises(flow.FlowError):
            self.complete(task=None)
        self.complete()
        with self.assertRaises(flow.FlowError):
            self.complete(task=None)

    def test_parent_requires_final_test_against_current_whole_feature(self):
        # T001 is the final verifier. Its own file stays untouched when T002 changes.
        self.write_tasks(self.task(), self.task('T002', scope=['src/two.py'], kinds=['实现']))
        self.approve_all()
        self.evidence(task='T001')
        self.complete('T001')
        (self.repo / 'src/two.py').write_text('value = 200\n')
        self.evidence(task='T002')
        self.complete('T002')
        # Every individual task has a current passing test; only aggregate proof is stale.
        with self.assertRaises(flow.FlowError):
            self.complete(task=None)
        self.evidence(task='T001')
        self.complete(task=None)
        self.assertEqual(flow.document(self.f / 'spec.md')[0]['development_status'], '已完成')

    def test_parent_rechecks_code_even_if_tasks_are_checked(self):
        self.approve_all()
        self.evidence()
        self.complete()
        (self.repo / 'src/one.py').write_text('value = 123\n')
        with self.assertRaises(flow.FlowError):
            self.complete(task=None)

    def test_settle_and_progress_assessment_do_not_turn_unknown_into_pass(self):
        self.approve_all()
        record = self.evidence(outcome='unknown', progress=None)
        (self.f / 'recovery.md').write_text('进程已结束；现场修改已核对，尚未验证。\n')
        args = SimpleNamespace(feature=self.feature_arg, attempt=record['attempt_id'],
                               evidence='recovery.md', reason='保存修改后重新测试')
        with patch.object(flow, 'alive_group', return_value=False):
            flow.settle(args)
        flow.assess(args)
        saved = flow.records(self.f)[0]
        self.assertEqual(saved['outcome'], 'unknown')
        self.assertTrue(saved['progress'])
        self.assertIn('settled_at', saved)
        with self.assertRaises(flow.FlowError):
            self.complete()


class HistoryLimitTests(FlowFixture):
    def test_repair_budget_accumulates_across_distinct_native_runs(self):
        for _ in range(2):
            self.evidence(phase='implement', outcome='failed', repair=True, progress=True)
        self.history(repair=True)  # Third repair is allowed.
        self.evidence(phase='implement', outcome='failed', repair=True, progress=True)
        with self.assertRaises(flow.FlowError):
            self.history(repair=True)  # A new run cannot buy a fourth repair.
        # A genuinely different problem has its own repair budget.
        self.history(problem='P-independent', repair=True)

    def test_failed_problem_cannot_bypass_repair_accounting_with_fresh_run(self):
        self.evidence(phase='implement', outcome='failed', progress=True)
        with self.assertRaises(flow.FlowError):
            self.history(repair=False)
        self.history(repair=True)

    def test_upgrade_and_replan_each_have_one_task_wide_budget(self):
        self.history(upgrade=True, replan=True)
        self.evidence(phase='implement', upgrade=True, replan=True)
        for flag in ('upgrade', 'replan'):
            for problem in ('P-shared', 'P-renamed'):
                with self.subTest(flag=flag, problem=problem):
                    with self.assertRaises(flow.FlowError):
                        self.history(problem=problem, **{flag: True})
        self.history(problem='P-renamed')

    def test_no_progress_limit_spans_runs_and_unknown_requires_settlement(self):
        self.evidence(phase='implement', outcome='failed', progress=False)
        self.history(repair=True)
        self.evidence(phase='implement', outcome='unknown', progress=None,
                      settled_at='2026-11-10T01:00:00+00:00')
        with self.assertRaises(flow.FlowError):
            self.history(repair=True)
        self.history(problem='P-independent')

    def test_cli_success_without_semantic_progress_counts_as_no_progress(self):
        for _ in range(2):
            self.evidence(phase='implement', outcome='passed', progress=None)
        with self.assertRaises(flow.FlowError):
            self.history()

    def test_recorded_progress_breaks_consecutive_stall_but_not_total_budget(self):
        self.evidence(phase='implement', outcome='failed', progress=False, repair=True)
        self.evidence(phase='implement', outcome='failed', progress=True, repair=True)
        self.evidence(phase='implement', outcome='failed', progress=False, repair=True)
        self.history(phase='test')  # Only one consecutive stalled attempt.
        with self.assertRaises(flow.FlowError):
            self.history(repair=True)  # Total budget remains exhausted.

    def test_unsettled_unknown_blocks_dispatch_even_for_different_problem(self):
        self.evidence(outcome='unknown', progress=None)
        with self.assertRaises(flow.FlowError):
            self.history(problem='P-independent', phase='test')


class NativeResultContractTests(FlowFixture):
    def test_explicit_success_creates_usable_test_evidence(self):
        result = self.run_fake_test()
        self.assertEqual(result['outcome'], 'passed')
        self.assertEqual(flow.records(self.f)[0]['run_id'], 'fake-native-run')
        self.complete()

    def test_missing_exit_code_cannot_count_as_success(self):
        result = self.run_fake_test(output={'stdout': 'looks successful'})
        self.assertNotEqual(result['outcome'], 'passed')
        with self.assertRaises(flow.FlowError):
            self.complete()

    def test_incomplete_native_json_remains_unknown(self):
        result = self.run_fake_test(stdout='{"run_id":')
        self.assertEqual(result['outcome'], 'unknown')
        self.assertFalse(flow.tasks(self.f)['T001']['checked'])
        with self.assertRaises(flow.FlowError):
            self.complete()

    def test_zero_shell_exit_does_not_override_native_failure(self):
        result = self.run_fake_test(native_status='failed')
        self.assertNotEqual(result['outcome'], 'passed')
        with self.assertRaises(flow.FlowError):
            self.complete()

    def test_unstructured_blocking_review_cannot_complete_through_execute(self):
        self.write_tasks(self.task(independent='是'))
        self.approve_all()
        self.evidence(phase='test',outcome='passed',progress=True)
        result=self.run_fake_test(phase='review',output={'exit_code':0,'stdout':json.dumps({'approved':True,'findings':['P1: blocking defect'],'summary':'blocking issue'})})
        self.assertEqual(result['outcome'],'failed')
        self.assertFalse(result['review_approved'])
        with self.assertRaises(flow.FlowError):self.complete()

    def test_nonzero_launcher_exit_does_not_override_success_payload(self):
        result = self.run_fake_test(returncode=1)
        self.assertNotEqual(result['outcome'], 'passed')
        with self.assertRaises(flow.FlowError):
            self.complete()


class ScopedVerificationTests(FlowFixture):
    def set_scope(self, task_id, coverage):
        path = self.f/'tasks.md'
        task = flow.tasks(self.f)[task_id]
        text = path.read_text()
        path.write_text(text[:task['end']].rstrip() + '\n  - 验证范围：' +
                        json.dumps(coverage) + '\n\n' + text[task['end']:])

    def scoped_pass(self, task='T001', command='python -m unittest', **details):
        definition = flow.tasks(self.f)[task]
        version = flow.test_contexts(self.f, definition)[command]
        return self.evidence(task=task, command=command, test_context=version,
                             after_test_context=version, git_before={'head': 'fixture'},
                             git_after={'head': 'fixture'}, **details)

    def test_parent_reuses_integration_evidence_when_an_unrelated_task_is_retested(self):
        cmd = 'python -m unittest'
        self.write_tasks(self.task(kinds=('实现',)), self.task('T002', scope=('src/two.py',)))
        self.set_scope('T001', {cmd: {'fixture': ['src/one.py']}})
        self.set_scope('T002', {cmd: {'fixture': ['src/two.py']}})
        self.approve_all()
        self.scoped_pass('T001')
        self.scoped_pass('T002')
        self.complete('T001')
        self.complete('T002')
        (self.repo/'src/one.py').write_text('value = 3\n')
        with self.assertRaisesRegex(flow.FlowError, 'T001 缺少当前版本测试'):
            self.complete(None)
        flow.update_task(self.f, 'T001', 状态='测试中')
        self.scoped_pass('T001')
        self.complete('T001')
        self.assertEqual(self.complete(None)['status'], '已完成')

    def test_changing_shared_input_invalidates_only_commands_that_use_it(self):
        first, second = 'test view', 'test contract'
        task = self.task()
        task['验证命令'] = [first, second]
        self.write_tasks(task)
        self.set_scope('T001', {first: {'fixture': ['src/one.py']},
                                 second: {'fixture': ['src/one.py', 'src/two.py']}})
        self.approve_all()
        self.scoped_pass(command=first)
        self.scoped_pass(command=second)
        (self.repo/'src/two.py').write_text('value = 4\n')
        with self.assertRaisesRegex(flow.FlowError, r"\['test contract'\]"):
            self.complete()
        self.scoped_pass(command=second)
        self.assertEqual(self.complete()['status'], '已完成')

    def test_later_failure_or_mutation_supersedes_a_scoped_pass(self):
        cmd = 'python -m unittest'
        self.set_scope('T001', {cmd: {'fixture': ['src/one.py']}})
        self.approve_all()
        self.scoped_pass()
        self.scoped_pass(outcome='failed')
        with self.assertRaisesRegex(flow.FlowError, '缺少当前版本测试'):
            self.complete()
        self.scoped_pass(after_feature_context='changed-during-test')
        with self.assertRaisesRegex(flow.FlowError, '缺少当前版本测试'):
            self.complete()

    def test_native_run_emits_reusable_scoped_evidence(self):
        self.set_scope('T001', {'python -m unittest': {'fixture': ['src/one.py']}})
        record = self.run_fake_test()
        self.assertEqual(record['outcome'], 'passed')
        self.assertEqual(record['test_context'], record['after_test_context'])
        self.assertEqual(self.complete()['status'], '已完成')

    def test_scope_must_match_approved_commands_and_repositories(self):
        self.edit_meta('plan.md', scoped_verification=True)
        with self.assertRaisesRegex(flow.FlowError, '缺少逐命令验证范围'):
            flow.validate(self.f)
        with self.subTest('unregistered command'):
            self.set_scope('T001', {'test other': {'fixture': ['src/one.py']}})
            with self.assertRaisesRegex(flow.FlowError, '逐条对应验证命令'):
                flow.validate(self.f)
        with self.subTest('unregistered repository'):
            self.write_tasks(self.task())
            self.set_scope('T001', {'python -m unittest': {'other': ['src/one.py']}})
            with self.assertRaisesRegex(flow.FlowError, '验证范围的仓库不在本需求范围'):
                flow.validate(self.f)


class ImplementationPromptTests(FlowFixture):
    def test_prompt_assigns_full_task_to_one_agent_and_references_relevant_context(self):
        self.write_tasks(self.task())
        prompt = flow.phase_prompt(
            self.f, flow.tasks(self.f)['T001'], 'implement', 'T001'
        )
        self.assertIn('只实施 T001', prompt)
        self.assertIn('默认不再启动子 Agent', prompt)
        self.assertIn('仅按需定位', prompt)
        for phrase in ('自行委派', '切模型', '一层子 Agent', '最多两个'):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, prompt)


class ReviewSchemaTests(unittest.TestCase):
    def test_string_finding_cannot_hide_a_blocking_issue(self):
        self.assertFalse(flow.review_ok({'approved':True,'findings':['P1: blocking defect'],'summary':'blocking issue'}))

    def test_unknown_or_contradictory_findings_cannot_pass(self):
        for value in ({}, {'severity':'unrecognized'}, {'severity':'high','blocking':False}, {'severity':'low','blocking':True}, {'severity':'low','blocking':'false'}):
            with self.subTest(value=value):self.assertFalse(flow.review_ok({'approved':True,'findings':[value],'summary':'review'}))

    def test_real_fenced_review_output_and_empty_findings_are_valid(self):
        value=flow.parse_review('```json\n{"approved":true,"findings":[],"summary":"checked"}\n```')
        self.assertTrue(flow.review_ok(value))

class IndependentReviewTests(FlowFixture):
    def test_dot_relative_scope_allows_the_same_file_that_validate_accepted(self):
        self.write_tasks(self.task(scope=['./src/one.py']))
        flow.validate(self.f)
        before = {'head': 'test', 'changes': {}}
        after = {'head': 'test', 'changes': {
            'src/one.py': {'status': ' M', 'hash': 'new-content'}}}
        self.assertEqual(flow.changed_outside(before, after, ['./src/one.py']), [])

    def test_outside_modification_is_detected_without_blame_for_existing_dirt(self):
        before = {'head': 'test', 'changes': {
            'unrelated.py': {'status': ' M', 'hash': 'preexisting'}}}
        inside_only = {'head': 'test', 'changes': {
            **before['changes'], 'src/one.py': {'status': ' M', 'hash': 'new'}}}
        self.assertEqual(flow.changed_outside(before, inside_only, ['src/one.py']), [])
        outside_changed = {'head': 'test', 'changes': {
            **inside_only['changes'], 'unrelated.py': {'status': ' M', 'hash': 'changed'}}}
        self.assertEqual(flow.changed_outside(before, outside_changed, ['src/one.py']),
                         ['unrelated.py'])

    def test_changed_source_in_directory_symlink_invalidates_passing_test(self):
        linked_source = self.repo / 'linked-source'
        linked_source.mkdir()
        (linked_source / 'value.py').write_text('value = 1\n')
        (self.repo / 'src' / 'linked').symlink_to(linked_source, target_is_directory=True)
        self.write_tasks(self.task(scope=['src']))
        # Both rejecting linked directories up front and hashing their contents
        # are safe policies; silently certifying stale contents is not.
        with self.assertRaises(flow.FlowError):
            self.approve_all()
            self.evidence()
            (linked_source / 'value.py').write_text('value = 2\n')
            self.complete()

    def test_scope_must_reject_directory_symlink_outside_repository(self):
        outside = self.root / 'outside-source'
        outside.mkdir()
        (outside / 'value.py').write_text('value = 1\n')
        (self.repo / 'src' / 'linked').symlink_to(outside, target_is_directory=True)
        self.write_tasks(self.task(scope=['src']))
        with self.assertRaises(flow.FlowError):
            flow.validate(self.f)

    def write_resume(self, *, code_dir=None, **input_changes):
        self.approve_all()
        run = self.root / '.specify/workflows/runs/previous-native-run'
        run.mkdir(parents=True, exist_ok=True)
        inputs = {'feature': self.feature_arg, 'task_id': 'T001',
                  'problem_id': 'P-shared', 'phase': 'test',
                  'code_dir': str(self.repo) if code_dir is None else code_dir,
                  'plan_version': flow.versions(self.f)[1]}
        inputs.update(input_changes)
        (run / 'inputs.json').write_text(json.dumps({'inputs': inputs}))
        (run / 'state.json').write_text(json.dumps({'status': 'failed'}))
        return run.name

    def test_resume_revalidates_current_approval_before_launch(self):
        run = self.write_resume()
        with (self.f / 'spec.md').open('a') as handle:
            handle.write('\n新增验收要求。\n')
        args = SimpleNamespace(feature=self.feature_arg, task='T001', phase='test',
            problem='P-shared', repair=False, upgrade=False, replan=False,
            previous=None, resume=run, model=None, why=None, effort=None,
            command='python -m unittest', timeout=5)
        with patch.object(flow.subprocess, 'Popen') as dispatch, \
             patch.object(flow, 'alive_group', return_value=False):
            with self.assertRaises(flow.FlowError):
                flow.execute(args)
            dispatch.assert_not_called()

    def test_resume_cannot_move_test_evidence_to_another_repository(self):
        # Native workflow.yml embeds the original repo in its shell `cd`.
        # A remapped alias must not let the old run certify the new repo's files.
        old_repo = self.root / 'repositories' / 'old-fixture'
        old_repo.mkdir()
        run = self.write_resume(code_dir=str(old_repo))
        with self.assertRaises(flow.FlowError):
            self.run_fake_test(resume=run)

    def test_resume_rechecks_native_identity_and_plan_version(self):
        for changes in ({'feature': 'specs/another-feature'}, {'task_id': 'T999'},
                        {'problem_id': 'P-another'}, {'phase': 'implement'},
                        {'plan_version': 'previous-plan-version'}):
            with self.subTest(changes=changes):
                run = self.write_resume(**changes)
                with self.assertRaises(flow.FlowError):
                    self.run_fake_test(resume=run)

    def test_resume_does_not_reset_the_no_progress_budget(self):
        run = self.write_resume()
        for _ in range(2):
            self.evidence(phase='implement', outcome='passed', progress=None)
        with self.assertRaises(flow.FlowError):
            self.run_fake_test(resume=run)

    def test_same_process_cannot_take_a_second_global_writer_lease(self):
        with flow.locked():
            with self.assertRaises(flow.FlowError):
                with flow.locked():
                    self.fail('Two writers acquired the global lease')
        # The lock must be released after the writer leaves the critical section.
        with flow.locked():
            pass


if __name__ == '__main__':
    unittest.main()
