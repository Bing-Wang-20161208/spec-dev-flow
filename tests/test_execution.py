"""Synthetic end-to-end contracts. Real Git, fake native process, no external calls."""
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace as Args
from unittest.mock import patch

import yaml

import test_flow
from test_flow import FlowFixture, flow


class ExecutionFixture(FlowFixture):
    setup_delivery = test_flow.DeliveryTests.setup_delivery

    def setUp(self):
        super().setUp()
        self.git('init', '-q')
        self.git('add', 'src')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '-qm', 'baseline')
        self.file = self.repo / 'src/one.py'

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args])

    def implement(self, status='delivered', summary='完成文案修改'):
        return self.run_fake_test(phase='implement', last_message=json.dumps(
            dict(status=status, summary=summary), ensure_ascii=False))

    def prompt(self, result):
        path = self.f/'evidence'/result['attempt_id']/'workflow.yml'
        workflow = yaml.safe_load(path.read_text())
        self.assertEqual(workflow['steps'][0]['prompt'], '{{ inputs.prompt }}')
        return workflow['inputs']['prompt']['default']


class ScenarioTests(ExecutionFixture):
    def test_01_local_copy(self):
        self.setup_delivery('轻量')
        self.approve('combined')
        before = flow.git_snapshot(self.repo)
        self.file.write_text('label = "new"')
        self.assertFalse(flow.changed_outside(before, flow.git_snapshot(self.repo), ['src/one.py']))
        self.assertEqual(self.implement()['outcome'], 'passed')

    def test_02_page(self):
        self.setup_delivery()
        self.file.write_text('def page(text): return (text.strip(), "/detail")')
        script = 'from src.one import page; assert page(" new ") == ("new", "/detail")'
        subprocess.run([flow.sys.executable, '-B', '-c', script], cwd=self.repo, check=True)
        self.implement()
        self.run_fake_test()
        flow.completed(Args(feature=self.feature_arg, task='T001',
                            acceptance='page shows new text', preserved='page links to /detail'))
        self.complete(None)

    def test_03_multiple_entries(self):
        self.setup_delivery('严格', independent=True, 风险因素='["多入口"]')
        path = self.f/'tasks.md'
        path.write_text(path.read_text().replace('["src/one.py"]', '["src/one.py", "src/two.py"]'))
        prompt = self.prompt(self.implement())
        for entry in ('one.py', 'two.py'):
            self.assertIn(entry, prompt)
        self.run_fake_test()
        with self.assertRaisesRegex(flow.FlowError, '独立检查'):
            self.complete()

    def test_04_missing_design(self):
        self.edit_meta('spec.md', ui=dict(confirmed=True, needed=True, file='demo', page='demo'))
        with self.assertRaisesRegex(flow.FlowError, 'node'):
            self.approve('review')
        self.edit_meta('spec.md', ui=dict(confirmed=True, needed=True, file='demo', page='demo', node='42'))
        self.setup_delivery(验收标准='核对宽度 375 与 1280')
        result = self.implement('blocked', '设计不可读，尚未核对')
        self.assertIn('375 与 1280', self.prompt(result))
        self.assertNotEqual(result['outcome'], 'passed')

    def test_05_preservation(self):
        self.setup_delivery('严格', independent=True)
        self.run_fake_test()
        self.file.write_text('target = "/wrong"')
        self.run_fake_test()
        verdict = dict(approved=False, findings=[dict(severity='high', blocking=True,
                       message='target differs from /detail')], summary='unexpected change')
        result = self.run_fake_test(phase='review', last_message=json.dumps(verdict))
        self.assertIn('保留原有跳转目标', self.prompt(result))
        with self.assertRaisesRegex(flow.FlowError, '失败|独立检查'):
            self.complete()

    def test_06_mock(self):
        self.edit_meta('plan.md', api=dict(confirmed=True, needed=True, mock=True,
                                          real_ready=False, openapi='schema'))
        self.write_tasks(self.task(), self.task('T002', kinds=['联调']))
        with self.assertRaisesRegex(flow.FlowError, 'mock 清理'):
            self.approve_all()
        self.write_tasks(self.task(), self.task('T002', kinds=['联调','mock清理']))
        self.file.write_text('def load(real, mock): return mock if mock is not None else real()')
        subprocess.run([flow.sys.executable, '-B', '-c',
                        'from src.one import load; assert load(lambda: 1/0, []) == []'],
                       cwd=self.repo, check=True)
        self.assertEqual(self.implement()['outcome'], 'passed')

    def test_07_wait_for_api(self):
        self.edit_meta('plan.md', api=dict(confirmed=True, needed=True, mock=False,
                                          real_ready=False, openapi='schema'))
        self.write_tasks(self.task(kinds=['联调','总体验证']))
        with self.assertRaisesRegex(flow.FlowError, '等待接口'):
            self.implement()
        self.assertEqual(flow.tasks(self.f)['T001']['状态'], '等待接口')
        self.assertEqual(flow.records(self.f), [])

    def test_08_cleanup(self):
        self.write_tasks(self.task(kinds=['mock清理','总体验证']))
        before = flow.git_snapshot(self.repo)
        self.file.unlink()
        self.assertFalse(flow.changed_outside(before, flow.git_snapshot(self.repo), ['src/one.py']))
        (self.repo/'src/two.py').unlink()
        self.assertEqual(flow.changed_outside(before, flow.git_snapshot(self.repo), ['src/one.py']),
                         ['src/two.py'])

    def test_09_correction(self):
        self.setup_delivery()
        self.approve_all()
        self.evidence(command='python -m unittest')
        path = self.f/'tasks.md'
        path.write_text(path.read_text().replace('保留原有跳转目标', '保留新增约束') +
                        '  - 本轮目标：只改第一行\n  - 依据路径：["evidence/decision.md"]\n')
        (self.f/'evidence/decision.md').write_text('核对第一行')
        with self.assertRaisesRegex(flow.FlowError, '计划未确认'):
            flow.validate(self.f, True)
        result = self.implement()
        prompt = self.prompt(result)
        self.assertNotIn('fixture current catalog', prompt)
        for term in ('保留新增约束', '只改第一行', 'evidence/decision.md'):
            self.assertIn(term, prompt)
        with self.assertRaisesRegex(flow.FlowError, '测试'):
            self.complete()

    def test_10_interrupt(self):
        result = self.run_fake_test(phase='implement', stdout='{')
        self.assertEqual(result['outcome'], 'unknown')
        with self.assertRaisesRegex(flow.FlowError, 'settle'):
            self.history()

    def test_11_cross_repository(self):
        second = self.root/'repositories'/'other'
        subprocess.run(['git','init','-q',str(second)], check=True)
        (self.root/'.specify/flow.local.yml').write_text(yaml.safe_dump({
            'repositories': {'fixture': str(self.repo), 'other': str(second)}}))
        self.edit_meta('spec.md', repositories=['fixture','other'])
        self.setup_delivery()
        with self.assertRaisesRegex(flow.FlowError, '严格'):
            self.approve_all()
        self.setup_delivery('严格', independent=True, 风险因素='["跨仓库"]')
        path = self.f/'tasks.md'
        block = path.read_text().split('## 实施')[1]
        path.write_text(path.read_text()+block.replace('T001','T002').replace('仓库：fixture','仓库：other'))
        self.approve_all()
        before = flow.feature_context(self.f)
        (second/'src').mkdir()
        (second/'src/one.py').write_text('other=1')
        self.assertNotEqual(before, flow.feature_context(self.f))

    def test_12_review_counterexample(self):
        self.setup_delivery('严格', independent=True)
        self.assertFalse(flow.review_ok(dict(approved=True, summary='checked', findings=[
            dict(severity='medium', blocking=True, message='regression')])))
        review = self.run_fake_test(phase='review', last_message=json.dumps(
            dict(approved=True, findings=[], summary='checked')))
        self.assertFalse(review['review_approved'])


class DeliveryResultTests(ExecutionFixture):
    def test_paused_response_is_not_a_delivery_even_after_test(self):
        result = self.run_fake_test(phase='implement', last_message='已暂停，工作区无改动')
        self.assertNotEqual(result['outcome'], 'passed')
        self.assertEqual(result['model_observation']['call_status'], 'succeeded')
        self.run_fake_test()
        with self.assertRaisesRegex(flow.FlowError, '交付'):
            self.complete()

    def test_report_distinguishes_response_delivery_and_legacy(self):
        self.implement('waiting', '等待补充设计')
        self.evidence(phase='implement')
        report = flow.model_report(Args(since=None, until=None))
        groups = {g['execution_channel']:g for g in report['groups']}
        self.assertEqual(groups['unknown']['delivery_statuses'], {'unrecorded':1})
        self.assertEqual(groups['codex-cli']['calls']['succeeded'], 1)
        self.assertEqual(groups['codex-cli']['delivery_statuses'], {'waiting':1})

    def test_review_and_implementation_read_the_same_confirmed_evidence(self):
        self.setup_delivery(本轮目标='仅变更首行', 依据路径='["evidence/note.md"]')
        note = self.f/'evidence/note.md'
        note.parent.mkdir()
        note.write_text('核对旧版')
        for result in [self.implement(), self.run_fake_test(phase='review', last_message='{}')]:
            prompt = self.prompt(result)
            for term in ('仅变更首行', 'evidence/note.md', '跳转规则需要变化'):
                self.assertIn(term, prompt)
        note.write_text('依据更改')
        with self.assertRaisesRegex(flow.FlowError, '计划未确认'):
            flow.validate(self.f, True)
        self.setup_delivery(依据路径='["../README.md"]')
        with self.assertRaisesRegex(flow.FlowError, '依据路径'):
            self.approve_all()

    def test_invalid_or_incomplete_verdict(self):
        for value in ['null','[]','{}','{"status":"delivered"}','{"status":"paused","summary":"wait"}']:
            self.assertEqual(flow.implementation_result(value), 'unknown')


class ScopedNativeTest(ExecutionFixture):
    def test_native_shell_reuse_requires_stable_declared_input(self):
        cmd = "grep -q '^value = 1$' src/one.py"
        task = self.task()
        task['验证命令'] = [cmd]
        self.write_tasks(task)
        with (self.f/'tasks.md').open('a') as stream:
            stream.write('  - 验证范围：' + json.dumps({cmd: {'fixture': ['src/one.py']}}) + '\n')
        self.approve_all()
        with patch.object(flow, 'alive_group', return_value=False):
            result = flow.execute(Args(
                feature=self.feature_arg, task='T001', phase='test', command=cmd,
                problem=None, previous=None, resume=None, repair=False, upgrade=False,
                replan=False, why=None, timeout=20))
        self.assertEqual(result['outcome'], 'passed')
        (self.repo/'src/two.py').write_text('value = 10\n')
        self.assertEqual(self.complete()['status'], '已完成')
        self.complete(None)
        self.file.write_text('value = 42\n')
        with self.assertRaisesRegex(flow.FlowError, '缺少当前版本测试'):
            self.complete(None)


class ExternalAgentTests(ExecutionFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, CODEX_THREAD_ID='', FLOW_SESSION_ID='author'))
        self.enterContext(patch.object(flow, 'codex', side_effect=AssertionError('unexpected Codex lookup')))
        self.setup_delivery(independent=True)
        self.command = "grep -q '^value = 42$' src/one.py"
        tasks = self.f/'tasks.md'
        tasks.write_text(tasks.read_text().replace('python -m unittest', self.command))
        self.approve_all()
        for phase in ('implement', 'review'):
            flow.select_model(Args(feature=self.feature_arg, task='T001', phase=phase, channel='external',
                                   model='fixture', effort=None, quote='fixture selection', source='fixture'))

    def args(self, phase):
        return Args(feature=self.feature_arg, task='T001', phase=phase, channel='external', model='fixture',
                    effort=None, repair=False, upgrade=False, replan=False, previous=None, problem=None,
                    resume=None, command=self.command, why=None, timeout=20)

    def finish(self, start, summary, changes=None):
        return flow.finish_direct(Args(feature=self.feature_arg, attempt=start['attempt_id'], status='delivered',
                                       summary=summary, changes=json.dumps(changes or {})))

    def test_external_delivery_with_native_shell_and_independent_review(self):
        start = flow.start_direct(self.args('implement'))
        self.file.write_text('value = 42\n')
        with patch.dict(os.environ, FLOW_SESSION_ID='reviewer'):
            with self.assertRaisesRegex(flow.FlowError, '仅原'):
                self.finish(start, 'other writer')
            with self.assertRaisesRegex(flow.FlowError, '主会话'):
                flow.start_direct(self.args('review'))
        self.finish(start, 'updated value', {'src/one.py':flow.file_hash(self.file)})
        # Process inspection can be restricted in a sandbox. Run the real Spec Kit shell.
        with patch.object(flow, 'alive_group', return_value=False):
            result = flow.execute(self.args('test'))
        self.assertEqual((result['execution_channel'], result['outcome']), ('shell', 'passed'))
        with self.assertRaisesRegex(flow.FlowError, '其他会话'):
            flow.start_direct(self.args('review'))
        os.environ['FLOW_SESSION_ID'] = 'reviewer'
        review = flow.start_direct(self.args('review'))
        self.assertIn('只读', review['prompt'])
        verdict = dict(approved=True, summary='verified assignment', preservation='other file intact', findings=[])
        self.assertTrue(self.finish(review, json.dumps(verdict))['review_approved'])
        flow.completed(Args(feature=self.feature_arg, task='T001', acceptance='value verified', preserved='other intact'))
        self.complete(None)
        report = flow.model_report(Args(since=None, until=None))
        self.assertEqual({row['phase'] for row in report['direct_attempts']}, {'implement', 'review'})
        self.assertEqual(report['reviews_with_blockers']['denominator'], 1)

    def test_review_rejects_changes_and_missing_preservation(self):
        review = flow.start_direct(self.args('review'))
        original = self.file.read_text()
        self.file.write_text('value = 42\n')
        verdict = json.dumps(dict(approved=True, summary='verified assignment', findings=[]))
        with self.assertRaisesRegex(flow.FlowError, '独立检查期间'):
            self.finish(review, verdict, {'src/one.py':flow.file_hash(self.file)})
        self.file.write_text(original)
        self.assertEqual(self.finish(review, verdict)['outcome'], 'failed')


class DirectTests(ExecutionFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, CODEX_THREAD_ID='owner'))
        self.setup_delivery()
        self.approve_all()
        self.select()

    def select(self, channel='main-session'):
        return flow.select_model(Args(feature=self.feature_arg, task='T001', phase='implement',
                                      channel=channel, model='fixture-current-model', effort=None,
                                      quote='使用指定模型', source='fixture'))

    def start(self, **kwargs):
        options = dict(feature=self.feature_arg, task='T001', problem='P-shared',
                       repair=False, upgrade=False, replan=False, phase='implement',
                       previous=None, model='fixture-current-model', effort=None)
        return flow.start_direct(Args(**{**options, **kwargs}))['attempt_id']

    def end(self, attempt, changes=None, status='delivered'):
        return flow.finish_direct(Args(feature=self.feature_arg, attempt=attempt,
            changes=json.dumps(changes or {}), status=status, summary='核对实际差异'))

    def recover(self, attempt, owner='owner'):
        proof = self.f/'evidence/recovery.json'
        flow.put(proof, dict(attempt_id=attempt, owner=owner, stopped=True,
                            stop_evidence='已核对会话与进程停止',workspace='仅修改文案'))
        return flow.settle(Args(feature=self.feature_arg, attempt=attempt, stopped_owner=owner,
                                evidence='evidence/recovery.json', reason='保留已核对的改动'))

    def test_direct_end_to_end(self):
        attempt = self.start()
        self.file.write_text('label = "new"')
        result = self.end(attempt, {'src/one.py':flow.file_hash(self.file)})
        self.assertEqual(result['outcome'], 'passed')
        with self.assertRaises(flow.FlowError):
            self.end(attempt)
        row = flow.records(self.f)[0]
        self.assertNotIn('run_id', row)
        self.assertNotIn('model_observation', row)
        self.assertEqual(row['actual_model'], 'unknown')
        report = flow.model_report(Args(since=None,until=None))
        self.assertEqual(report['groups'], [])
        self.assertEqual(len(report['direct_attempts']), 1)
        with self.assertRaisesRegex(flow.FlowError,'测试'):
            self.complete()
        self.run_fake_test()
        flow.completed(Args(feature=self.feature_arg,task='T001',acceptance='检查文案',preserved='检查跳转'))
        self.complete(None)

    def test_model_owner_and_approval(self):
        for kwargs in [dict(model='other'),dict(effort='high')]:
            with self.assertRaisesRegex(flow.FlowError,'人工选择'):
                self.start(**kwargs)
        with patch.dict(os.environ, CODEX_THREAD_ID=''), self.assertRaisesRegex(flow.FlowError,'标识'):
            self.start()
        self.select('codex-cli')
        with self.assertRaisesRegex(flow.FlowError, '入口'):
            self.start()
        self.select()
        (self.f/'plan.md').write_text((self.f/'plan.md').read_text()+'changed')
        with self.assertRaisesRegex(flow.FlowError,'计划未确认'):
            self.start()
        self.assertEqual(flow.records(self.f), [])

    def test_global_exclusion_and_owner(self):
        attempt = self.start()
        with patch.dict(os.environ, CODEX_THREAD_ID='other'):
            for operation in (self.start, self.approve_all, self.select, self.complete,
                              lambda:flow.execute(Args(feature=self.feature_arg)),
                              lambda:self.end(attempt),lambda:self.recover(attempt, None)):
                with self.assertRaisesRegex(flow.FlowError, '主会话'):
                    operation()
            self.assertEqual(flow.records(self.f)[0]['outcome'], 'pending')
        self.end(attempt)

    def test_scope_and_editor_changes_do_not_release_lease(self):
        other = self.repo/'src/two.py'
        other.write_text('user draft')
        attempt = self.start()
        self.file.write_text('expected')
        manifest = {'src/one.py':flow.file_hash(self.file)}
        self.file.write_text('concurrent')
        with self.assertRaisesRegex(flow.FlowError,'并发'):
            self.end(attempt, manifest)
        other.write_text('user changes')
        with self.assertRaisesRegex(flow.FlowError, '越出'):
            self.end(attempt, manifest)
        self.assertEqual(other.read_text(),'user changes')
        with self.assertRaisesRegex(flow.FlowError,'主会话'):
            self.start()

    def test_deleted_file_and_staged_change(self):
        attempt = self.start()
        self.file.unlink()
        self.git('add','src/one.py')
        with self.assertRaisesRegex(flow.FlowError,'暂存区'):
            self.end(attempt, {'src/one.py':'missing'})
        self.git('restore','--staged','src/one.py')
        self.end(attempt, {'src/one.py':'missing'})

    def test_changed_decision_preserved_on_recovery(self):
        attempt = self.start()
        path = self.f/'tasks.md'
        path.write_text(path.read_text().replace('只调整提示文案','用户更改了范围'))
        before = path.read_bytes()
        with self.assertRaisesRegex(flow.FlowError,'需求文件'):
            self.end(attempt)
        self.recover(attempt)
        self.assertEqual(before, path.read_bytes())
        with self.assertRaisesRegex(flow.FlowError,'计划未确认'):
            self.start()

    def test_interruption_and_cross_channel_retry(self):
        attempt = self.start()
        with patch.dict(os.environ, CODEX_THREAD_ID='replacement'):
            with self.assertRaises(flow.FlowError):
                self.recover(attempt, 'wrong-owner')
            with self.assertRaisesRegex(flow.FlowError, '原主会话停止'):
                self.recover(attempt)
        self.recover(attempt)
        with patch.dict(os.environ, CODEX_THREAD_ID='replacement'):
            with self.assertRaises(flow.FlowError):
                self.end(attempt)
            self.assertNotIn('run_id',flow.records(self.f)[0])
            self.select('codex-cli')
            result = self.implement()
            self.assertEqual(result['previous_attempt'],attempt)
            self.assertIn('evidence/recovery.json', self.prompt(result))
            self.assertIn(f'evidence/{attempt}/result.json', self.prompt(result))
            self.select()
            with self.assertRaisesRegex(flow.FlowError, '连续两轮'):
                self.start()

    def test_direct_blocked_cannot_be_hidden_by_tests(self):
        attempt = self.start()
        self.end(attempt,status='blocked')
        self.run_fake_test()
        with self.assertRaisesRegex(flow.FlowError,'交付'):
            self.complete()
        with self.assertRaisesRegex(flow.FlowError,'修复'):
            self.start()

    def test_integration_waits_before_acquiring_lease(self):
        self.edit_meta('plan.md',api=dict(needed=True, confirmed=True, mock=False,
                                         real_ready=False, openapi='schema'))
        self.setup_delivery(kinds=['联调','总体验证'])
        self.approve_all()
        self.select()
        with self.assertRaisesRegex(flow.FlowError,'等待接口'):
            self.start()
        self.assertEqual(flow.records(self.f), [])

    def test_recovery_requires_stopped_owner_or_verified_reboot(self):
        with patch.object(flow,'boot_identity',return_value='boot-one'):
            attempt = self.start()
        (self.f/'tasks.md').rename(self.f/'tasks.saved')
        with patch.dict(os.environ, CODEX_THREAD_ID='replacement'):
            for boot in ('boot-one',None):
                with patch.object(flow,'boot_identity',return_value=boot), self.assertRaises(flow.FlowError):
                    self.recover(attempt)
            with patch.object(flow,'boot_identity',return_value='boot-two'):
                self.recover(attempt)
        self.assertFalse((self.f/'tasks.md').exists())
        self.assertEqual(flow.records(self.f)[0]['outcome'],'unknown')
        with flow.locked():
            pass

    def test_new_user_decision_during_start_is_preserved(self):
        prepare = flow.prepare_attempt
        def edit_while_starting(f,args):
            result = prepare(f,args)
            flow.update_task(f,'T001',状态='等待用户',阻塞='新问题')
            return result
        with patch.object(flow,'prepare_attempt',side_effect=edit_while_starting):
            with self.assertRaisesRegex(flow.FlowError,'需求文件变化'):
                self.start()
        self.assertEqual(flow.tasks(self.f)['T001']['状态'],'等待用户')
        self.assertEqual(flow.records(self.f),[])

    def test_mixed_permission_and_content_change(self):
        attempt = self.start()
        self.file.write_text('expected')
        self.file.chmod(0o755)
        with self.assertRaisesRegex(flow.FlowError,'权限'):
            self.end(attempt,{'src/one.py':flow.file_hash(self.file)})

    def test_cross_repo_change_cannot_hide_behind_clean_target(self):
        second = self.root/'repositories'/'other'
        subprocess.run(['git','init','-q',str(second)], check=True)
        (self.root/'.specify/flow.local.yml').write_text(yaml.safe_dump({
            'repositories': {'fixture':str(self.repo),'other':str(second)}}))
        self.edit_meta('spec.md', repositories=['fixture','other'])
        self.setup_delivery('严格',independent=True,风险因素='["跨仓库"]')
        self.approve_all()
        self.select()
        attempt = self.start()
        (second/'unrelated').write_text('unexpected')
        with self.assertRaisesRegex(flow.FlowError,'其他仓库'):
            self.end(attempt)


class BranchTests(ExecutionFixture):
    def setUp(self):
        super().setUp()
        self.setup_delivery(real_branches=True)
        self.approve('review')
        self.approve('plan')
        self.remote = self.root/'remote.git'
        self.git('init', '-q', '--bare', str(self.remote))
        self.git('remote', 'add', 'origin', str(self.remote))
        self.git('push', '-q', 'origin', 'HEAD:develop')
        self.original = self.git('branch', '--show-current')
        self.branch = 'codex/001-contract'

    def test_fetch_new_tip_once_then_verify_even_on_same_commit(self):
        old = self.git('rev-parse', 'origin/develop')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '-qm', 'remote advance', '--allow-empty')
        latest = self.git('rev-parse', 'HEAD')
        self.git('push', '-q', str(self.remote), 'HEAD:develop')
        self.git('switch', '-q', '--detach', old.decode().strip())
        self.assertEqual(self.git('rev-parse', 'origin/develop'), old)
        with self.assertRaisesRegex(flow.FlowError, 'prepare-branches'):
            flow.validate(self.f, True)
        info = flow.prepare_branches(self.f)
        self.assertEqual(info['fixture']['commit'], latest.decode().strip())
        self.assertEqual(self.git('rev-parse', 'HEAD'), latest)
        self.assertEqual(self.git('branch', '--show-current').decode().strip(), self.branch)
        self.assertEqual(self.git('for-each-ref', '--format=%(upstream)', 'refs/heads/'+self.branch).strip(), b'')
        self.file.write_text('pending')
        self.remote.rename(self.root/'offline.git')
        self.assertEqual(flow.prepare_branches(self.f), info)
        self.assertEqual(self.file.read_text(), 'pending')
        flow.validate(self.f, True)
        self.git('switch', '-q', self.original.decode().strip())
        self.assertEqual(self.git('rev-parse', 'HEAD'), latest)
        with self.assertRaisesRegex(flow.FlowError, '切回需求分支'):
            flow.validate(self.f, True)

    def test_missing_remote_ref_does_not_use_stale_cache_or_default_branch(self):
        self.git('push', '-q', str(self.remote), 'HEAD:main', ':develop')
        self.git('rev-parse', '--verify', 'origin/develop')
        with self.assertRaisesRegex(flow.FlowError, '无法拉取 origin/develop'):
            flow.prepare_branches(self.f)
        self.assertEqual(self.git('branch', '--show-current'), self.original)
        config = self.root/'.specify/flow.local.yml'
        with config.open('a') as stream:
            stream.write('branch_bases:\n  fixture: main\n')
        self.assertEqual(flow.prepare_branches(self.f)['fixture']['base'], 'origin/main')

    def test_dirty_tree_and_unverified_existing_branch_block_preparation(self):
        self.file.write_text('pending')
        with self.assertRaisesRegex(flow.FlowError, '工作区有改动'):
            flow.prepare_branches(self.f)
        self.assertEqual(self.file.read_text(), 'pending')
        self.file.write_text('value = 1\n')
        self.git('branch', self.branch)
        with self.assertRaisesRegex(flow.FlowError, '同名分支'):
            flow.prepare_branches(self.f)
        self.assertEqual(self.git('branch', '--show-current'), self.original)

    def test_no_switch_before_approval_or_when_another_repo_fails(self):
        self.edit_meta('plan.md', changed=True)
        with self.assertRaisesRegex(flow.FlowError, '执行计划未确认'):
            flow.prepare_branches(self.f)
        second = self.root/'second'
        self.git('init', '-q', str(second))
        with self.assertRaisesRegex(flow.FlowError, '无法拉取'):
            flow.branches.ensure(self.f, {'a': self.repo, 'b': second}, {}, save=flow.put)
        self.assertEqual(self.git('branch', '--show-current'), self.original)
        self.assertFalse((self.f/'evidence/branches.json').exists())

    def test_no_dispatch_or_completion_without_preparation(self):
        args = Args(feature=self.feature_arg, task='T001')
        with patch.dict(os.environ, CODEX_THREAD_ID='owner'), patch.object(flow, 'alive_group', return_value=False):
            for operation in (flow.start_direct, flow.execute, flow.completed):
                with self.subTest(operation=operation), self.assertRaisesRegex(flow.FlowError, 'prepare-branches'):
                    operation(args)
        self.assertEqual(flow.records(self.f), [])

    def test_mixed_bases_and_loss_of_ancestry(self):
        second = self.root/'second'
        self.git('push', '-q', str(self.remote), 'HEAD:main')
        self.git('clone', '-q', '-b', 'main', str(self.remote), str(second))
        targets = {'app': self.repo, 'other': second}
        bases = {'other': 'main'}
        info = flow.branches.ensure(self.f, targets, bases, save=flow.put)
        self.assertEqual(info['app']['base'], 'origin/develop')
        self.assertEqual(info['other']['base'], 'origin/main')
        self.assertEqual(flow.branches.ensure(self.f, targets, bases), info)
        self.git('switch', '-q', '--orphan', 'unrelated')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '-qm', 'unrelated', '--allow-empty')
        self.git('branch', '-f', self.branch, 'HEAD')
        self.git('switch', '-q', self.branch)
        with self.assertRaisesRegex(flow.FlowError, '不包含已记录的基线'):
            flow.branches.ensure(self.f, targets, bases)
