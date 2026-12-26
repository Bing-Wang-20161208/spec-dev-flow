#!/usr/bin/env python3
"""Local checks around native Spec Kit; no independent workflow engine."""
from __future__ import annotations
import argparse, contextlib, datetime as dt, fcntl, hashlib, json, os, re
import shlex, shutil, signal, subprocess, sys, tempfile, time, uuid
from pathlib import Path
import yaml
import branches
import notify
import delivery
from delivery import FlowError, require

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {'待开发', '开发中', '测试中', '已完成', '异常', '等待用户', '等待接口'}
FIELDS = ('仓库', '范围', '依赖', '类型', '独立检查', '验证命令', '状态', '下一步', '阻塞', '证据')
VOLATILE = {'状态', '下一步', '阻塞', '证据', '最近执行', '待确认标识', '模型选择', '验收记录'}

def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
def digest(value): return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()
def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.'+path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f: f.write(content); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def put(path, value): atomic(path, json.dumps(value, ensure_ascii=False, indent=2)+'\n')
def read(path): return json.loads(path.read_text())
def feature(value):
    p = (ROOT/value).resolve()
    require(p.is_relative_to(ROOT/'specs') and p != ROOT/'specs', '需求目录必须位于 specs 内')
    require((p/'spec.md').is_file(), '缺少 spec.md')
    return p

def document(path):
    s = path.read_text()
    match = re.match(r'\A---\n(.*?)\n---\n(.*)\Z', s, re.S)
    require(match is not None, str(path.name)+' 缺少 YAML 前置元数据')
    meta = yaml.safe_load(match[1]) or {}
    require(isinstance(meta, dict), '文档元数据必须是对象')
    return meta, match[2]
def write_document(path, meta, body):
    atomic(path, '---\n'+yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)+'---\n'+body)
def tasks(f):
    text=(f/'tasks.md').read_text(); heads=list(re.finditer(r'^- \[([ xX])\] (T\d+) (.+)$', text, re.M))
    require(heads, 'tasks.md 必须有原生 - [ ] Txxx 任务')
    candidate_lines=re.findall(r'^- \[[^\n]*?\] T[^\n]*$',text,re.M)
    require(len(candidate_lines)==len(heads),'存在格式错误的任务 ID 或勾选，不能忽略')
    require(len({m[2] for m in heads})==len(heads), '任务 ID 重复')
    out={}
    for i,m in enumerate(heads):
        end=heads[i+1].start() if i+1<len(heads) else len(text)
        block = text[m.end():end]
        fields = {}
        for key, value in re.findall(r'^  - ([^：\n]+)：([^\n]*)$', block, re.M):
            require(key not in fields, f'{m[2]} 字段重复：{key}')
            fields[key] = value
        missing=set(FIELDS)-fields.keys();require(not missing, m[2]+' 缺字段 '+','.join(sorted(missing)))
        for key in ('范围','依赖','类型','验证命令','证据'):
            try: fields[key]=json.loads(fields[key])
            except ValueError: raise FlowError(m[2]+' '+key+' 必须是 JSON 数组')
            require(isinstance(fields[key],list) and all(isinstance(x,str) for x in fields[key]),m[2]+' '+key+' 必须是字符串数组')
        if '验证范围' in fields:
            try:
                scopes = json.loads(fields['验证范围'])
            except ValueError as exc:
                raise FlowError(m[2]+' 验证范围必须是 JSON 对象') from exc
            require(isinstance(scopes, dict) and set(scopes) == set(fields['验证命令'])
                    and all(command.strip() for command in scopes),
                    m[2]+' 验证范围必须逐条对应验证命令')
            for coverage in scopes.values():
                require(isinstance(coverage, dict) and coverage and all(
                    isinstance(paths, list) and paths and all(
                        isinstance(path, str) and path.strip() and path == path.strip()
                        and not Path(path).is_absolute() and '..' not in Path(path).parts
                        for path in paths)
                    for paths in coverage.values()), m[2]+' 验证范围需要仓库别名及非空相对路径数组')
            fields['验证范围'] = scopes
        require(fields['状态'] in STATUSES, m[2]+' 状态无效')
        require(fields['独立检查'] in ('是','否'),m[2]+' 独立检查必须是 是/否')
        require(bool(fields['范围']),m[2]+' 需要明确相关文件/目录范围')
        fields.update(id=m[2],title=m[3],checked=m[1].lower()=='x',start=m.start(),end=end,block=block)
        require(fields['checked']==(fields['状态']=='已完成'),m[2]+' 勾选与状态冲突')
        out[m[2]]=fields
    for t in out.values(): require(all(x in out and x!=t['id'] for x in t['依赖']),t['id']+' 依赖不存在/依赖自己')
    def visit(n, trail):
        require(n not in trail,'任务依赖存在循环')
        for d in out[n]['依赖']:visit(d,trail|{n})
    for n in out:visit(n,set())
    return out

def update_task(f, task_id, **changes):
    t = tasks(f)[task_id]
    text = (f/'tasks.md').read_text()
    atomic(f/'tasks.md', render_update(text, t, changes))

def render_update(text, t, changes):
    block=text[t['start']:t['end']]
    for key,value in changes.items():
        require(key in VOLATILE,'不能通过进度更新改任务定义')
        rendered=json.dumps(value,ensure_ascii=False) if isinstance(value,(list,dict)) else str(value).replace('\n',' ')
        pattern=r'(^  - '+re.escape(key)+'：)[^\n]*$'
        if re.search(pattern,block,re.M):block=re.sub(pattern,lambda m:m[1]+rendered,block,flags=re.M)
        else:
            # Keep runtime fields above the next Markdown section heading.
            heading = re.search(r'^#{1,6} ', block, re.M)
            end = heading.start() if heading else len(block)
            block = block[:end].rstrip() + '\n  - ' + key + '：' + rendered + '\n\n' + block[end:]
    if '状态' in changes:
        block=re.sub(r'^- \[[ xX]\]', '- [x]' if changes['状态']=='已完成' else '- [ ]',block,count=1)
        if changes['状态'] != '等待用户':
            block = re.sub(r'^  - 待确认标识：[^\n]*\n', '', block, flags=re.M)
    return text[:t['start']]+block+text[t['end']:]

def spec_version(f):
    spec,body=document(f/'spec.md')
    sm={k:v for k,v in spec.items() if k not in ('review_approval','pending_decisions','release','development_status','final_verification')}
    return digest(json.dumps(sm,ensure_ascii=False,sort_keys=True)+body)

def plan_version(f, sv):
    plan, body = document(f/'plan.md')
    pm = {k: v for k, v in plan.items() if k not in ('plan_approval', 'pending_decisions')}
    # Availability is user-provided operational data; business/interface changes remain in the plan body.
    if isinstance(pm.get('api'),dict):pm['api']={k:v for k,v in pm['api'].items() if k not in ('real_ready','base_url','readiness_source')}
    definitions = tasks(f) if (f/'tasks.md').is_file() else {}
    defs = [{k: v for k, v in t.items() if k not in VOLATILE|{'checked','start','end','block'}}
            for t in definitions.values()]
    for task in defs:
        if '本轮目标' in task:
            require(delivery.specific(task['本轮目标']), '本轮目标需具体')
        if '依据路径' in task:
            paths = delivery.labels(task, '依据路径')
            require(all(delivery.local_proof(f, path) for path in paths), '依据路径必须指向本需求 evidence 内的文件')
            task['依据路径'] = {path: file_hash(f/path) for path in sorted(paths)}
    return digest(sv+json.dumps(pm,ensure_ascii=False,sort_keys=True)+body+json.dumps(defs,ensure_ascii=False,sort_keys=True))

def versions(f):
    sv = spec_version(f)
    return sv, plan_version(f, sv)

def configured_repos():
    d=yaml.safe_load((ROOT/'.specify/flow.local.yml').read_text())
    require(isinstance(d,dict) and isinstance(d.get('repositories'),dict),'缺少仓库配置')
    return {k:Path(v).resolve() for k,v in d['repositories'].items()}

def validate_spec(spec, repos):
    if 'delivery' in spec:
        require(type(spec['delivery']) is int and spec['delivery'] == 1, '不支持的 delivery 版本')
    sources = spec.get('sources')
    require(isinstance(sources, list) and sources and all(isinstance(source, str) and source.strip() for source in sources),
            '至少需要当前需求文档来源')
    repositories = spec.get('repositories')
    require(isinstance(repositories, list) and repositories and all(isinstance(alias, str) and alias in repos for alias in repositories),
            '需求仓库缺失或不在团队清单')
    ui = spec.get('ui')
    require(isinstance(ui, dict) and ui.get('confirmed') is True and isinstance(ui.get('needed'), bool),
            '评审前需确认是否补 UI')
    if ui['needed']:
        require(all(ui.get(key) for key in ('file', 'page', 'node')), 'UI 需要 MasterGo file/page/node 定位信息')

def require_approvals(spec, plan, sv, pv):
    require(spec.get('review_approval',{}).get('version')==sv,'评审未确认或内容已变化')
    require(plan.get('plan_approval',{}).get('version')==pv,'执行计划未确认或范围已变化')

def feature_repos(f):
    return branches.workspace(f, configured_repos())

def feature_branches(f, spec, ts, repos, *, prepare=False, worktree=False):
    if 'delivery' not in spec:
        require(not prepare, '旧版需求不自动切换分支')
        return {}
    config = yaml.safe_load((ROOT/'.specify/flow.local.yml').read_text())
    targets = {t['仓库']: repos[t['仓库']] for t in ts.values()}
    require(ROOT not in targets.values(), '不能在需求中心创建业务分支')
    use_worktree = bool(worktree or config.get('worktree'))
    return branches.ensure(f, targets, config.get('branch_bases', {}), save=put if prepare else None, worktree=use_worktree)

def prepare_branches(f, *, worktree=False):
    with locked():
        spec, plan, ts, _, sv, pv = validate(f)
        require_approvals(spec, plan, sv, pv)
        require(not spec.get('pending_decisions') and not plan.get('pending_decisions'), '需求或计划仍待确认')
        require(not any(d.get('outcome') == 'pending' for other in (ROOT/'specs').iterdir()
                        if other.is_dir() for d in records(other)), '存在未结束批次，先核对执行与恢复')
        return feature_branches(f, spec, ts, configured_repos(), prepare=True, worktree=worktree)

def validate(f, execution=False):
    spec,_=document(f/'spec.md');plan,_=document(f/'plan.md');ts=tasks(f);configured=configured_repos()
    validate_spec(spec, configured)
    repos = branches.workspace(f, configured)
    api = plan.get('api')
    require(isinstance(api, dict) and api.get('confirmed') is True and isinstance(api.get('needed'), bool),
            '实施前需确认 mock/真实接口情况')
    if api['needed']:
        require(isinstance(api.get('mock'),bool) and isinstance(api.get('real_ready'),bool),'缺少 mock/真实接口可用情况')
        openapi = api.get('openapi')
        sources = [openapi] if isinstance(openapi, str) else openapi
        require(isinstance(sources, list) and sources and all(isinstance(source, str) and source.strip() for source in sources),
                '缺少有效的仓库 OpenAPI 来源')
        if api['real_ready']:
            base_url = api.get('base_url')
            require(isinstance(base_url, str) and base_url.strip(),'真实接口可用但缺少接口地址')
        kinds={k for t in ts.values() for k in t['类型']}
        require('联调' in kinds,'涉及接口的需求需要明确联调任务')
        if api['mock']:require('mock清理' in kinds,'mock 需求需要临时 mock 清理任务')
    delivery.validate(spec, plan, ts)
    scoped = plan.get('scoped_verification', False)
    require(type(scoped) is bool, 'scoped_verification 必须是布尔值')
    for t in ts.values():
        require(t['仓库'] in spec['repositories'],t['id']+' 仓库不在本需求范围')
        require(repos[t['仓库']].is_dir(),'目标仓库不存在')
        require(t['验证命令'],t['id']+' 缺少实际验证命令')
        require(not scoped or '验证范围' in t, t['id']+' 缺少逐命令验证范围')
        fingerprint(repos[t['仓库']],t['范围'])
        for coverage in t.get('验证范围', {}).values():
            require(coverage.keys() <= set(spec['repositories']), t['id']+' 验证范围的仓库不在本需求范围')
            for name, paths in coverage.items():
                fingerprint(repos[name], paths)
        if '任务上下文' in t:
            require(delivery.specific(t['任务上下文']), t['id']+' 需要具体的任务上下文')
    sv,pv=versions(f)
    if execution:
        require_approvals(spec, plan, sv, pv)
        feature_branches(f, spec, ts, configured)
    return spec,plan,ts,repos,sv,pv

def file_hash(p):
    h=hashlib.sha256()
    with p.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def scope_files(repo, scopes, *, attributes=False):
    entries={};ignored={'.git','node_modules','__pycache__','.venv','.next','dist'}
    def walk(p,ancestors):
        resolved=p.resolve();require(resolved.is_relative_to(repo),'范围内软链接越出仓库')
        if p.is_dir():
            require(resolved not in ancestors,'范围内存在目录循环链接')
            for child in sorted(p.iterdir()):
                if child.name not in ignored:yield from walk(child,ancestors|{resolved})
        else:yield p
    for scope in scopes:
        p=repo/scope;require(p.resolve().is_relative_to(repo),'代码范围越出仓库')
        for x in walk(p,set()):
            if x.is_file():
                entries[str(x.relative_to(repo))] = (
                    [x.lstat().st_mode, os.readlink(x) if x.is_symlink() else None]
                    if attributes else file_hash(x))
            elif not x.exists():entries[str(x.relative_to(repo))]='missing'
    return entries

def fingerprint(repo, scopes):
    return digest(json.dumps(scope_files(repo, scopes),sort_keys=True))

def feature_context(f):
    repos=feature_repos(f);sv,pv=versions(f)
    return digest(sv+pv+json.dumps({t['id']:fingerprint(repos[t['仓库']],t['范围']) for t in tasks(f).values()},sort_keys=True))

def test_contexts(f, task, command=None):
    """Only approved command inputs can make a test result reusable."""
    if '验证范围' not in task:
        return None
    repos = feature_repos(f)
    _, pv = versions(f)
    plan, _ = document(f/'plan.md')
    api = plan.get('api', {})
    scopes = task['验证范围']
    commands = scopes if command is None else (command,)
    return {
        cmd: digest(json.dumps({
            'plan': pv, 'api': api, 'task': task['id'], 'command': cmd,
            'inputs': {name: [str(repos[name]), fingerprint(repos[name], paths)]
                       for name, paths in scopes[cmd].items()},
        }, sort_keys=True)) for cmd in commands
    }

def git_snapshot(repo):
    def git(*args):return subprocess.run(['git','-C',str(repo),*args],capture_output=True,timeout=15)
    root=git('rev-parse','--show-toplevel')
    require(root.returncode==0 and Path(root.stdout.decode().strip()).resolve()==repo,'代码目录必须是独立 Git 仓库')
    head=git('rev-parse','HEAD');status=git('status','--porcelain=v1','-z','--untracked-files=all')
    require(status.returncode==0,'无法核对 git status')
    chunks=status.stdout.decode().split('\0');changes={};i=0
    while i<len(chunks):
        item=chunks[i];i+=1
        if not item:continue
        name=item[3:];path=repo/name
        if item[:2]=='??' and any(part in ('node_modules','__pycache__','.venv','.next','dist')
                                  for part in Path(name).parts):
            continue
        require(path.resolve().is_relative_to(repo),'Git 变更路径越出仓库')
        changes[name]={'status':item[:2],'hash':file_hash(path) if path.is_file() else 'missing',
                       'mode': path.lstat().st_mode if path.exists() or path.is_symlink() else None}
        if path.is_symlink():
            changes[name]['link'] = os.readlink(path)
        if item[0] in 'RC' or item[1] in 'RC':
            if i<len(chunks):changes[chunks[i]]={'status':'rename-source','hash':'missing'};i+=1
    index = git('ls-files', '--stage', '-z')
    require(index.returncode == 0, '无法核对 Git 暂存区')
    return {'head':head.stdout.decode().strip() if head.returncode==0 else 'unborn',
            'index': digest(index.stdout), 'changes':changes}

def changed_outside(before,after,scopes):
    scopes=[os.path.normpath(x) for x in scopes]
    changed=[n for n in before['changes'].keys()|after['changes'].keys() if before['changes'].get(n)!=after['changes'].get(n)]
    return [n for n in changed if not any(scope=='.' or n==scope.rstrip('/') or n.startswith(scope.rstrip('/')+'/') for scope in scopes)]

def context_version(f,repo,t):
    sv,pv=versions(f);plan,_=document(f/'plan.md')
    version = sv+pv+fingerprint(repo,t['范围'])+json.dumps(plan.get('api',{}),sort_keys=True)
    if '验证范围' in t:
        version += json.dumps(test_contexts(f, t), sort_keys=True)
    return digest(version)

def records(f):
    result=[]
    for p in sorted((f/'evidence').glob('*/result.json')):
        try:d=read(p)
        except (ValueError,OSError) as e:raise FlowError('证据损坏，先核对：'+str(p)) from e
        d['_path']=p;result.append(d)
    return sorted(result,key=lambda x:x['started_at'])

def model_observation(diagnostic='', *, response_received=False, stage='execution', elapsed=None):
    category, status, basis = 'unknown', 'unknown', 'insufficient_evidence'
    if response_received:
        category, status, basis = None, 'succeeded', 'native_response_completed'
    elif stage in ('catalog', 'selection'):
        category, status, basis = stage, 'not_started', 'preflight_check'
    elif stage in ('timeout', 'interrupted'):
        category, basis = stage, 'execution_stopped'
    else:
        signatures = (
            ('authentication', r'invalid_api_key|authenticationerror|incorrect api key|unexpected status (?:code[: ]*)?(?:401|403)\b'),
            ('rate_limit', r'rate_limit_exceeded|ratelimiterror|unexpected status (?:code[: ]*)?429\b'),
            ('model_unavailable', r'model_not_found|unknown model|model[^\n]{0,100}(?:not found|does not exist|not available)|unsupported model'),
            ('tool_compatibility', r'(?:does not support|not supported|unsupported)[^\n]{0,60}(?:tool calls|tools|function calling)|(?:tool calls|tools|function calling)[^\n]{0,60}(?:not supported|unsupported)'),
            ('connection', r'error sending request for url|upstream connect error|provider[^\n]{0,60}(?:connection refused|connection reset|timed out)'),
        )
        for candidate, pattern in signatures:
            if re.search(pattern, diagnostic, re.I):
                category, status, basis = candidate, 'failed', 'codex_event_signature'
                break
    return {'call_status': status, 'failure_category': category, 'basis': basis,
            'stage': stage, 'elapsed_seconds': elapsed}

def model_diagnostics(stdout):
    messages = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('type') in ('error', 'turn.failed'):
            messages.append(json.dumps(event.get('error', event.get('message')), ensure_ascii=False))
    return '\n'.join(messages)

def report_time(value):
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None

def model_report(args):
    since = report_time(args.since) if args.since else None
    until = report_time(args.until) if args.until else None
    require(not args.since or since, '--since 需要带时区的 ISO 时间')
    require(not args.until or until, '--until 需要带时区的 ISO 时间')
    require(not (since and until) or since < until, '时间区间必须递增')
    groups, sources, unreadable, direct = {}, [], [], []
    reviews, with_findings = 0, 0
    for path in sorted((ROOT/'specs').glob('*/evidence/*/*.json')):
        if path.name not in ('result.json', 'model-check.json'):
            continue
        try:
            record = read(path)
            require(isinstance(record, dict), '执行记录必须是对象')
            if record.get('phase') not in ('implement', 'review'):
                continue
            started = report_time(record.get('started_at'))
            require(started is not None, '缺少有效执行时间')
            if (since and started < since) or (until and started >= until):
                continue
            state = record.get('delivery_status', 'unrecorded')
            require(state in ('delivered','blocked','waiting','unknown','unrecorded'), '实施结果格式无效')
            if record['phase'] == 'review' and path.name == 'result.json' and 'review_approved' in record:
                try:
                    verdict = parse_review(record.get('summary') or '')
                    findings = verdict.get('findings') if isinstance(verdict, dict) else None
                    if (isinstance(findings, list) and isinstance(verdict.get('approved'), bool)
                            and all(isinstance(x, dict) and isinstance(x.get('blocking'), bool)
                                    and delivery.specific(x.get('message')) for x in findings)):
                        reviews += 1
                        with_findings += any(x['blocking'] for x in findings)
                except (ValueError, AttributeError):
                    pass
            if is_direct(record):
                direct.append({'path': str(path.relative_to(ROOT)), 'started_at': record['started_at'],
                               'execution_channel': record['execution_channel'], 'phase': record['phase'],
                               'model': record.get('model'), 'reasoning_effort': record.get('reasoning_effort'),
                               'delivery_status': record.get('delivery_status'), 'outcome': record['outcome']})
                continue
            catalog = record.get('catalog') or {}
            require(isinstance(catalog, dict), '模型目录元数据格式无效')
            provider = record.get('provider') or catalog.get('provider') or 'unknown'
            channel = record.get('execution_channel') or 'unknown'
            model = record.get('model') or 'unknown'
            effort = record.get('reasoning_effort') or 'unknown'
            require(all(isinstance(item, str) for item in (provider, channel, model, effort)), '模型身份字段格式无效')
            observation = record.get('model_observation')
            require(observation is None or isinstance(observation, dict), '模型观测格式无效')
            if observation is None:
                observation = model_observation()
                observation['basis'] = 'legacy_record'
            status = observation.get('call_status', 'unknown')
            require(status in ('succeeded', 'failed', 'unknown', 'not_started'), '模型调用状态无效')
            category = observation.get('failure_category')
            require(category is None or isinstance(category, str), '失败分类格式无效')
            outcome = record.get('outcome', 'unknown')
            require(isinstance(outcome, str), '执行结果格式无效')
            elapsed = observation.get('elapsed_seconds')
            if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool) or not 0 <= elapsed < float('inf'):
                finished = report_time(record.get('finished_at'))
                elapsed = (finished-started).total_seconds() if finished and finished >= started else None
            key = (channel, provider, model, record['phase'], effort)
            group = groups.setdefault(key, {'execution_channel': channel, 'provider': provider,
                'model': model, 'phase': record['phase'], 'reasoning_effort': effort,
                'observations': 0, 'calls': dict.fromkeys(('succeeded', 'failed', 'unknown', 'not_started'), 0),
                'task_outcomes': {}, 'delivery_statuses': {}, 'failure_categories': {}, 'repair_attempts': 0,
                'actual_model_unknown': 0, 'execution_duration_samples': 0,
                'execution_duration_total_seconds': 0, 'preflight_duration_samples': 0,
                'preflight_duration_total_seconds': 0})
            group['observations'] += 1
            group['calls'][status] += 1
            group['task_outcomes'][outcome] = group['task_outcomes'].get(outcome, 0) + 1
            if record['phase'] == 'implement' and path.name == 'result.json':
                counts = group['delivery_statuses']
                counts[state] = counts.get(state, 0) + 1
            if category:
                group['failure_categories'][category] = group['failure_categories'].get(category, 0) + 1
            group['repair_attempts'] += bool(record.get('repair'))
            group['actual_model_unknown'] += record.get('actual_model') in (None, '', 'unknown')
            duration_kind = 'preflight' if path.name == 'model-check.json' else 'execution'
            if elapsed is not None:
                group[duration_kind+'_duration_samples'] += 1
                group[duration_kind+'_duration_total_seconds'] += elapsed
            sources.append({'path': str(path.relative_to(ROOT)), 'started_at': record['started_at'],
                            'call_status': status, 'classification_basis': observation.get('basis', 'unknown')})
        except (OSError, ValueError, TypeError, KeyError, FlowError):
            unreadable.append(str(path.relative_to(ROOT)))
    for group in groups.values():
        denominator = group['calls']['succeeded'] + group['calls']['failed']
        group['call_success_rate'] = {'numerator': group['calls']['succeeded'], 'denominator': denominator,
                                      'value': group['calls']['succeeded']/denominator if denominator else None}
        for kind in ('execution', 'preflight'):
            count = group[kind+'_duration_samples']
            total = group[kind+'_duration_total_seconds']
            group[kind+'_duration_mean_seconds'] = total/count if count else None
    return {'since': args.since, 'until': args.until, 'generated_at': now(),
            'groups': [groups[key] for key in sorted(groups)], 'sources': sources, 'direct_attempts': direct,
            'reviews_with_blockers': {'numerator': with_findings, 'denominator': reviews},
            'feedback': delivery.feedback_window(ROOT, since, until, report_time, tasks),
            'unreadable_records': unreadable}

def alive_group(pgid):
    if not pgid:return False
    proc=subprocess.run(['ps','-axo','pgid=,stat='],capture_output=True,text=True,timeout=5)
    require(proc.returncode==0,'当前执行环境不允许读取进程信息；必须先取得该能力再启动或接手任务')
    return any(parts[0]==str(pgid) and not parts[1].startswith('Z') for line in proc.stdout.splitlines() if len(parts:=line.split())>=2)
def stop_group(proc):
    if alive_group(proc.pid):os.killpg(proc.pid,signal.SIGTERM)
    deadline=time.monotonic()+2
    while alive_group(proc.pid) and time.monotonic()<deadline:time.sleep(.05)
    if alive_group(proc.pid):os.killpg(proc.pid,signal.SIGKILL)
    try:proc.wait(timeout=3)
    except subprocess.TimeoutExpired:pass
    require(not alive_group(proc.pid),'本次执行进程组未完全停止，必须人工核对')

@contextlib.contextmanager
def locked(*, closing=None):
    p=ROOT/'.specify/flow.lock';p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('a+') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise FlowError('已有中心执行者；同一时间只接受一个写入执行')
        # A direct writer lives across CLI invocations. Its pending evidence is the lease.
        for path in (ROOT/'specs').glob('*/evidence/*/result.json'):
            if path == closing:
                continue
            row = read(path)
            require(isinstance(row, dict), '无法核对执行记录 '+str(path))
            if is_direct(row) and row.get('outcome') == 'pending':
                raise FlowError('主会话正在实施，先结束或核对中断批次 '+str(path.relative_to(ROOT)))
        yield f


def codex():
    found=shutil.which('codex')
    if not found:
        p=Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex')
        if p.is_file():found=str(p)
    require(found,'未找到当前 Codex CLI');return found

def discover():
    env=os.environ.copy();cfg=yaml.safe_load((ROOT/'.specify/flow.local.yml').read_text());provider=cfg.get('provider')
    args=[codex(),'debug','models']
    if provider:args+=['-c','model_provider='+json.dumps(provider)]
    last=None
    for _ in range(2):
        try:
            p=subprocess.run(args,capture_output=True,text=True,timeout=25,env=env,check=True)
            d=json.loads(p.stdout);items=d['models'];require(isinstance(items,list),'模型目录结构无效')
            return items,{'captured_at':now(),'catalog_sha256':digest(p.stdout),'provider':provider,'source':'codex debug models with active configuration'}
        except (subprocess.SubprocessError,ValueError,KeyError,FlowError) as e:last=e
    raise FlowError('当前模型目录读取失败，停止派发；'+type(last).__name__)

def model_selections(task):
    try: selections = json.loads(task.get('模型选择', '{}'))
    except (TypeError, ValueError): raise FlowError('任务模型选择记录格式无效')
    require(isinstance(selections, dict), '任务模型选择记录必须是对象')
    return selections

def select_model(args):
    """Record a real user's model answer in the native task, for any execution entry."""
    require(args.phase in ('implement', 'review'), '模型选择仅用于实现或独立检查阶段')
    for value in (args.channel, args.model, args.quote, args.source):
        require(isinstance(value, str) and value.strip(), '需保存执行入口、模型、用户原话与来源')
    require(args.effort is None or isinstance(args.effort, str) and args.effort.strip(), '推理档位不能为空')
    f = feature(args.feature)
    with locked():
        spec, plan, ts, _, sv, pv = validate(f)
        require_approvals(spec, plan, sv, pv)
        require(not any(d.get('outcome') == 'pending' for d in records(f)), '存在未结束批次，先核对执行与恢复，不能更改模型选择')
        targets = {args.task: [args.phase]}
        for value in getattr(args, 'also', []):
            task_id, _, phase = value.partition(':')
            require(phase in ('implement', 'review'), '--also 格式为 Txxx:implement 或 Txxx:review')
            targets.setdefault(task_id, []).append(phase)
        selection = {'channel': args.channel.strip(), 'model': args.model.strip(),
                     'effort': args.effort, 'quote': args.quote.strip(), 'source': args.source.strip(),
                     'plan_version': pv, 'selected_at': now()}
        require(all(k in ts and not ts[k]['checked'] for k in targets), '任务不存在或已完成')
        text = (f/'tasks.md').read_text()
        for key in sorted(targets, key=lambda k: ts[k]['start'], reverse=True):
            task = ts[key]
            selections = model_selections(task)
            changes = {'模型选择': selections}
            pending = task.get('待确认标识', '')
            for phase in targets[key]:
                selections[phase] = selection
                model_key = 'model-' + phase
                if task['状态'] == '等待用户' and (pending == model_key or pending.startswith(model_key + '.')):
                    changes.update(状态='待开发' if phase == 'implement' else '测试中',
                                   下一步='按已保存的人工模型选择执行 ' + phase, 阻塞='无')
            text = render_update(text, task, changes)
        atomic(f/'tasks.md', text)
    return {'task': args.task, 'phase': args.phase, 'model_selection': selection, 'targets': targets}

def confirmed_model(task, phase, pv, channel):
    selection = model_selections(task).get(phase)
    require(isinstance(selection, dict), '缺少人工模型选择；先 request-decision 提问，收到用户答复后 select-model')
    require(selection.get('plan_version') == pv, '原模型选择的任务/计划版本已变化，需重新询问用户')
    require(selection.get('channel') == channel, '执行入口与用户模型选择不一致，需重新询问用户')
    require(all(isinstance(selection.get(k), str) and selection[k].strip() for k in ('model', 'quote', 'source')), '人工模型选择缺少模型、原话或来源')
    require(selection.get('effort') is None or isinstance(selection['effort'], str) and selection['effort'].strip(), '人工模型选择推理档位无效')
    return selection

def history_check(f,t,problem,phase,repair,upgrade,replan):
    history=records(f)
    for other in (ROOT/'specs').iterdir():
        if other.is_dir():
            for active in records(other):
                require(not (active.get('outcome')=='pending' and alive_group(active.get('pgid'))),'旧执行进程仍活跃，禁止并发接手')
    for d in history:
        if d.get('outcome')=='pending':
            require(not alive_group(d.get('pgid')),'旧执行者仍可能写入，不能接手')
            raise FlowError('存在未正常结束的批次 '+d['attempt_id']+'；先执行 settle 核对，再接续')
    same=[d for d in history if d['problem_id']==problem]
    task_history=[d for d in history if d['task_id']==t['id']]
    require(sum(bool(d.get('upgrade')) for d in task_history)+(1 if upgrade else 0)<=1,'该任务模型升级已达到一次')
    require(sum(bool(d.get('replan')) for d in task_history)+(1 if replan else 0)<=1,'该任务执行中重规划已达到一次')
    require(sum(bool(d.get('repair')) for d in same)+(1 if repair else 0)<=3,'同一问题已达到三轮修复上限')
    # No progress is a semantic assessment by the parent; unknown does not silently count as progress.
    tail=[]
    for d in reversed(same):
        if d.get('progress') is True:break
        if d['outcome'] in ('failed','unknown') or (d['phase']=='implement' and d.get('progress') is not True):tail.append(d)
    require(len(tail)<2,'连续两轮没有已记录的有效进展；停止自动执行并报告用户')
    if phase=='implement' and any(d['outcome']=='failed' for d in same):require(repair,'已有同问题失败；实现必须声明为修复，不能重置计数')
    for d in history:
        require(not (d.get('outcome')=='unknown' and not d.get('settled_at')),'存在未知结果，先 settle 核对后接续')
    return history

def parse_review(value):
    text=value.strip();fenced=re.fullmatch(r'```(?:json)?\s*(.*?)\s*```',text,re.S)
    return json.loads(fenced[1] if fenced else text)

def review_shape(verdict):
    if not isinstance(verdict,dict) or not isinstance(verdict.get('approved'),bool):return False
    if verdict.get('coverage_complete', True) is not True:return False
    if not isinstance(verdict.get('summary'),str) or not verdict['summary'].strip():return False
    findings=verdict.get('findings')
    if not isinstance(findings,list):return False
    for finding in findings:
        if not isinstance(finding,dict):return False
        severity=finding.get('severity')
        if not isinstance(severity,str) or severity.lower() not in {'critical','high','medium','low','info','p0','p1','p2','p3'}:return False
        if 'blocking' in finding and not isinstance(finding['blocking'],bool):return False
    return True

def review_ok(verdict):
    return (review_shape(verdict) and verdict['approved']
            and not any(f.get('blocking') or f['severity'].lower() in {'critical','high','p0','p1'}
                        for f in verdict['findings']))

def record_review(record, task, text):
    try:
        verdict = parse_review(text)
    except ValueError:
        verdict = {}
    approved = review_ok(verdict)
    if '风险' in task and review_shape(verdict):
        record['preservation'] = verdict.get('preservation')
        preserved = delivery.specific(record['preservation'])
        # A completed negative verdict can guide a repair. It never counts as a pass.
        if (not verdict['approved'] and preserved and verdict.get('coverage_complete') is True
                and any(f.get('blocking') is True for f in verdict['findings'])
                and record.get('summary') == text
                and all(isinstance(f.get('blocking'), bool) and isinstance(f.get('message'), str) and f['message'].strip()
                        for f in verdict['findings'])):
            record['reviewed_with_blockers'] = True
        approved = approved and preserved
    record['review_approved'] = approved
    if not approved:
        record.update(outcome='failed', error='独立检查未批准或未返回有效结论')


def dispatch_context(f, task, phase, repo, plan, pv, history):
    if phase == 'test':
        return {}
    context = {}
    if task['依赖']:
        definitions = tasks(f)
        context['prerequisites'] = {
            key: {'title': definitions[key]['title'], 'evidence': definitions[key]['证据'][-1:]}
            for key in task['依赖']
        }
    prior = next((row for row in reversed(history)
                  if row['task_id'] == task['id'] and row['phase'] == 'implement'), None)
    if prior:
        context['handoff'] = {'result': str(prior['_path'].relative_to(f)),
                              'recovery': prior.get('recovery_evidence'),
                              'outcome': prior['outcome']}
        summary = prior.get('summary')
        if isinstance(summary, str):
            try:
                report = parse_review(summary)
                if isinstance(report, dict) and isinstance(report.get('summary'), str):
                    summary = report['summary']
            except ValueError:
                pass  # Direct executors can supply plain text.
            context['handoff']['summary'] = summary[:600] + ('…（已截断，按需补读）' if len(summary) > 600 else '')
    if '风险' not in task:
        return context
    context['lessons'] = delivery.lessons(ROOT, f, task)
    if phase == 'review':
        files = scope_files(repo, task['范围'])
        base = digest(pv + str(repo) + json.dumps(plan['api'], sort_keys=True))
        if '验证范围' in task:
            repos = feature_repos(f)
            for coverage in task['验证范围'].values():
                for name, paths in coverage.items():
                    files.update({f'{name}:{path}' if repos[name] != repo else path: checksum
                                  for path, checksum in scope_files(repos[name], paths).items()})
        context.update(review_files=files, review_base=base,
                       review_scope=delivery.review_scope(task, history, files, base))
    return context

def phase_prompt(f,t,phase,problem,context=None):
    if phase == 'test':
        return ''
    model_policy='模型由使用方指定；需要指定或更换模型、推理档位或执行入口时先报告并等待使用方决定，不自行选择或替换。'
    model_policy += delivery.prompt(t, context or {}, phase)
    sources = (f'需求目录 {f}。仅按需定位 spec.md、plan.md、tasks.md 中与当前任务相关的条款、'
               '契约和已完成前置任务。读取目标仓库就近规则和受影响的调用方。')
    if phase=='review':
        extra = '、preservation(string)、coverage_complete(boolean)' if '风险' in t else ''
        return model_policy + (
            '独立代码检查，只读代码。' + sources +
            f'只检查 {t["id"]}：{t["title"]}，相关范围 {json.dumps(t["范围"], ensure_ascii=False)}。'
            '检查需求符合性、缺陷、回归及测试覆盖。按需核对任务验证范围，复用当前有效测试证据，'
            '仅对缺口或反例定向核验。不得修改任何文件。'
            f'按 {ROOT / "AGENTS.md"} 中的独立检查规则验证关键结论，在 summary 记录验证结果。'
            f'最后只输出 JSON 对象，字段 approved(boolean)、findings(array)、summary(string){extra}。'
            'findings 每项必须是对象，含 severity(critical/high/medium/low/info)、blocking(boolean)、message(string)，'
            '无问题则为空数组。阻塞问题存在时 approved=false。'
        )
    return model_policy + (
        f'按 {ROOT}/docs/workflow.md 的单任务执行规则工作。' + sources +
        f'只实施 {t["id"]}：{t["title"]}，范围 {json.dumps(t["范围"],ensure_ascii=False)}，问题 {problem}。'
        '同一责任人理解任务、实施、自测并修复。默认不再启动子 Agent；需要协助或独立检查时交主负责人安排。'
        '只执行变更及其影响范围的验证，报告实际结果、未覆盖项和已有证据。'
        '不勾选任务、不改需求中心、不增加无关配置、不提交或推送。验收含糊时停止并报告。'
        '自测优先验证具体行为。主负责人统一执行已确认的验证命令，避免双方重复跑同一套构建和测试。'
        '最后只输出 JSON 对象，status 为 delivered（已交付）、blocked（受阻）、waiting（等待决定或资料）'
        '或 unknown（结果未知），summary 为具体变更、验证、未解决问题及下一步的字符串。暂停不得报 delivered。'
    )


def implementation_result(text):
    try:
        value = parse_review(text)
    except ValueError:
        return 'unknown'
    if isinstance(value, dict) and delivery.specific(value.get('summary')):
        if value.get('status') in ('delivered', 'blocked', 'waiting'):
            return value['status']
    return 'unknown'

def prepare_attempt(f, args):
    spec,plan,ts,repos,sv,pv=validate(f,True)
    require(not spec.get('pending_decisions') and not plan.get('pending_decisions'), '需求或计划仍待确认')
    require(args.task in ts,'任务不存在')
    t = ts[args.task]
    repo = repos[t['仓库']]
    require(not t['checked'],'任务已完成；如需变更先更新范围并重新确认')
    require(all(ts[x]['checked'] for x in t['依赖']),'前置任务未完成')
    require(t['状态'] != '等待用户', '任务等待用户决定；记录回复并更新状态后再执行')
    problem=args.problem or t['id'];history=history_check(f,t,problem,args.phase,args.repair,args.upgrade,args.replan)
    if '联调' in t['类型'] and plan['api'].get('real_ready') is not True:
        update_task(f, t['id'], 状态='等待接口', 下一步='用户提供真实接口就绪信息和地址后接续联调',
                    阻塞='真实接口尚不可用')
        raise FlowError('真实接口尚不可用，已记录等待接口')
    prev=next((d for d in reversed(history) if d['task_id']==t['id'] and d['problem_id']==problem),None)
    if args.previous:
        prev=next((x for x in history if x['attempt_id']==args.previous),None)
        require(prev is not None and prev['task_id']==t['id'] and prev['problem_id']==problem,'接续必须保持原任务与问题身份')
        require(not alive_group(prev.get('pgid')),'旧执行进程仍活跃')
    return plan,t,repo,sv,pv,problem,history,prev


def attempt_record(f, args, task, repo, sv, pv, problem, prev, channel, selection):
    record = dict(attempt_id=uuid.uuid4().hex[:12], task_id=task['id'], problem_id=problem,
                  phase=args.phase, started_at=now(), outcome='pending', progress=None,
                  repair=args.repair, upgrade=args.upgrade, replan=args.replan,
                  previous_attempt=(prev or {}).get('attempt_id'), repo=str(repo), scope=task['范围'],
                  context_version=context_version(f,repo,task), feature_context=feature_context(f),
                  spec_version=sv, plan_version=pv, git_before=git_snapshot(repo),
                  execution_channel=channel, actual_model='unknown')
    if args.phase == 'implement':
        record['delivery_status'] = 'unknown'
    if selection:
        record.update(model_selection=selection, model=selection['model'], reasoning_effort=selection.get('effort'))
    return record


def protected_files(f):
    names = ['spec.md', 'plan.md', 'tasks.md']
    if (f/'evidence/branches.json').exists():
        names.append('evidence/branches.json')
    return {name:file_hash(f/name) if (f/name).is_file() else None
            for name in names}


def attempt_path(f, attempt):
    require(re.fullmatch(r'[A-Za-z0-9_-]+', attempt), '执行标识无效')
    path = f/'evidence'/attempt/'result.json'
    require(path.resolve() == path and path.is_file(), '执行证据不存在或路径异常')
    return path


def is_direct(record):
    return record.get('direct') is True or record.get('execution_channel') == 'main-session'


def current_owner():
    owner = os.environ.get('FLOW_SESSION_ID', '').strip() or os.environ.get('CODEX_THREAD_ID', '').strip()
    require(owner, '缺少当前主会话标识，无法直接实施')
    return owner


def boot_identity():
    """Optional local proof that no process from a previous boot can still run."""
    try:
        if sys.platform == 'darwin':
            value = subprocess.check_output(['/usr/sbin/sysctl','-n','kern.bootsessionuuid'],
                                            stderr=subprocess.DEVNULL, text=True, timeout=3)
        elif sys.platform.startswith('linux'):
            value = Path('/proc/sys/kernel/random/boot_id').read_text()
        else:
            return None
        return digest(str(uuid.UUID(value.strip())))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def other_repositories(f, repo):
    configured = feature_repos(f)
    spec, _ = document(f/'spec.md')
    return {name: digest(json.dumps(git_snapshot(configured[name]), sort_keys=True))
            for name in spec['repositories'] if configured[name] != repo}


def start_direct(args):
    f = feature(args.feature)
    require(f.parent == ROOT/'specs', '主会话试用仅支持 specs 下的一级需求目录')
    with locked():
        owner = current_owner()
        original = protected_files(f)
        source = (f/'tasks.md').read_text()
        plan, task, repo, sv, pv, problem, history, prev = prepare_attempt(f, args)
        channel = getattr(args, 'channel', 'main-session')
        require(channel not in ('codex-cli', 'shell'), '该入口使用 run 执行')
        selection = confirmed_model(task, args.phase, pv, channel)
        if args.phase == 'review':
            require(not any(row['task_id'] == task['id'] and row['phase'] == 'implement'
                            and row.get('owner') == owner for row in history),
                    '独立检查必须由其他会话执行')
        require((args.model, args.effort) == (selection['model'], selection.get('effort')),
                '主会话声明的模型或档位与人工选择不一致')
        record = attempt_record(f, args, task, repo, sv, pv, problem, prev, channel, selection)
        attempt = record['attempt_id']
        path = f/'evidence'/attempt/'result.json'
        require(path.resolve() == path, '直接实施证据目录不能通过软链接转移')
        context = dispatch_context(f, task, args.phase, repo, plan, pv, history)
        record.update(direct=True, owner=owner, boot=boot_identity(), scope_before=scope_files(repo, task['范围']),
                      attributes=scope_files(repo, task['范围'], attributes=True),
                      other_repositories=other_repositories(f, repo), **context)
        text = render_update(source, task, dict(
            状态='测试中' if args.phase == 'review' else '开发中', 下一步='用 direct-end 核对本次执行', 阻塞='无', 最近执行=attempt))
        require(digest(source) == original['tasks.md'] and versions(f) == (sv,pv)
                and protected_files(f) == original, '开始期间需求文件变化，重新核对授权')
        record['protected'] = original.copy()
        record['protected']['tasks.md'] = digest(text)
        path.parent.mkdir(parents=True)
        put(path, record)
        require(protected_files(f) == original, '登记期间需求文件变化，停止并核对本批次')
        atomic(f/'tasks.md', text)
        require(protected_files(f) == record['protected'] and versions(f) == (sv,pv),
                '登记期间需求文件变化，停止并核对本批次')
        return dict(attempt_id=attempt, owner=owner, task=task['id'], repo=str(repo), scope=task['范围'],
                    problem=problem, context=delivery.prompt(task,context,args.phase),
                    prompt=phase_prompt(f, task, args.phase, problem, context))


def finish_direct(args):
    f = feature(args.feature)
    path = attempt_path(f, args.attempt)
    with locked(closing=path):
        record = read(path)
        require(is_direct(record) and record['attempt_id'] == args.attempt
                and record['outcome'] == 'pending', '不是待结束的主会话批次')
        require(record['owner'] == current_owner(), '仅原主会话可结束此批次')
        require(delivery.specific(args.summary), '需要具体实施结果或停止原因')
        require(record['protected'] == protected_files(f), '需求文件已变化，先核对现场')
        _, _, ts, repos, sv, pv = validate(f, True)
        task = ts[record['task_id']]
        repo = repos[task['仓库']]
        require((sv,pv,str(repo)) == (record['spec_version'],record['plan_version'],record['repo']),
                '需求、依据或仓库已变化，先核对现场')
        before, after = record['git_before'], git_snapshot(repo)
        outside = changed_outside(before, after, record['scope'])
        require(not outside, '执行改动越出已确认任务范围：'+','.join(sorted(outside)))
        require(before['head'] == after['head'] and before['index'] == after['index'],
                'HEAD 或暂存区已变化，先核对现场')
        attributes = scope_files(repo, record['scope'], attributes=True)
        require(all(attributes[name] == old for name,old in record['attributes'].items()
                    if name in attributes and old != 'missing' and attributes[name] != 'missing'),
                '已有文件权限或链接变化，先核对现场')
        initial, final = record['scope_before'], scope_files(repo, record['scope'])
        delta = {name:final.get(name, 'missing') for name in initial.keys() | final.keys()
                 if initial.get(name, 'missing') != final.get(name, 'missing')}
        # A content-only manifest cannot acknowledge an unexpected mode or status change.
        git_changes = changed_outside(before, after, [])
        require(set(git_changes) <= delta.keys(), '存在无法归属的 Git 变化，先核对现场')
        require(json.loads(args.changes) == delta, '实际改动与主会话声明的路径或指纹不符，先核对并发修改')
        passed = args.status == 'delivered'
        record.update(git_after=after, changes=delta,
                      outcome='passed' if passed else 'failed', summary=args.summary, finished_at=now(),
                      after_context=context_version(f,repo,task), after_feature_context=feature_context(f),
                      progress=False)
        if record['phase'] == 'review':
            require(not delta and before == after and record['feature_context'] == record['after_feature_context'],
                    '独立检查期间代码发生变化，先核对现场')
            if passed:
                record_review(record, task, args.summary)
                passed = record['review_approved']
                record['progress'] = passed
        else:
            record['delivery_status'] = args.status
        require(record['other_repositories'] == other_repositories(f, repo),
                '本需求其他仓库发生变化，先核对现场')
        require(after == git_snapshot(repo) and final == scope_files(repo, record['scope'])
                and attributes == scope_files(repo,record['scope'],attributes=True),
                '核对期间代码发生变化，先检查并发修改')
        require(record['protected'] == protected_files(f), '核对期间需求文件发生变化')
        update_task(f, task['id'], 状态='测试中' if passed else '异常',
                    下一步='核对测试和审查证据后验收' if passed else '核对停止原因后接续',
                    阻塞='无' if passed else record.get('error', args.summary), 证据=task['证据']+[str(path.relative_to(f))])
        put(path, record)
        return {k:record[k] for k in ('attempt_id','task_id','delivery_status','review_approved','outcome','changes')
                if k in record}


def execute(args):
    f=feature(args.feature)
    with locked() as lease:
        alive_group(os.getpid())  # Verify process inspection before dispatch, never after spawning.
        plan,t,repo,sv,pv,problem,history,prev = prepare_attempt(f, args)
        if args.resume:
            inputs_file=ROOT/'.specify/workflows/runs'/args.resume/'inputs.json'
            require(inputs_file.is_file(),'原生 run 不存在')
            old=read(inputs_file)['inputs'];require(old['feature']==str(f.relative_to(ROOT)) and old['task_id']==t['id'] and old['problem_id']==problem and old['phase']==args.phase,'resume 不允许换需求、任务、问题或阶段')
            require(old.get('plan_version')==pv,'原生输入计划已变化，应核对后新建接续 run')
            require(old.get('code_dir')==str(repo),'原生 run 绑定了其他代码目录，不能挪用测试证据')
            if args.phase == 'test' and '验证范围' in t:
                require(old.get('test_command') == args.command, '接续不得更换测试命令')
            state=read(inputs_file.parent/'state.json');require(state['status'] in ('paused','failed'),'仅 paused/failed 可原生 resume；running 使用 settle 后新建接续')
        model=None;effort=None;catalog=None;selection=None
        if args.phase!='test':
            check_started, check_clock, check_stage = now(), time.monotonic(), 'selection'
            try:
                selection=confirmed_model(t,args.phase,pv,'codex-cli')
                require(args.model is None or args.model==selection['model'], '请求模型与用户选择不一致，不能自动换模型')
                require(args.effort is None or args.effort==selection.get('effort'), '请求推理档位与用户选择不一致，需重新询问用户')
                args.model=selection['model'];args.effort=selection.get('effort')
                args.why=args.why or '用户指定：'+selection['quote']
                check_stage = 'catalog'
                items,catalog=discover()
                require(isinstance(items, list) and all(isinstance(item, dict) for item in items), '模型目录候选格式无效')
                chosen=next((x for x in items if x.get('slug')==args.model and x.get('visibility')=='list'),None)
                if chosen is None:check_stage = 'selection'
                require(chosen is not None,'所选模型不在本次当前可选目录')
                levels=chosen.get('supported_reasoning_levels',[])
                require(isinstance(levels, list) and all(isinstance(level, dict) and isinstance(level.get('effort'), str) for level in levels), '模型推理档位目录格式无效')
                supported=[level['effort'] for level in levels]
                check_stage = 'selection'
                if args.effort:require(args.effort in supported,'所选模型不支持该推理档位')
            except (FlowError, OSError, ValueError, KeyError, yaml.YAMLError):
                config = yaml.safe_load((ROOT/'.specify/flow.local.yml').read_text())
                provider = catalog.get('provider') if catalog else config.get('provider')
                check_id = uuid.uuid4().hex[:12]
                put(f/'evidence'/check_id/'model-check.json', {
                    'attempt_id': check_id, 'task_id': t['id'], 'problem_id': problem,
                    'phase': args.phase, 'started_at': check_started, 'finished_at': now(),
                    'execution_channel': 'codex-cli', 'provider': provider,
                    'model': args.model, 'reasoning_effort': args.effort, 'actual_model': 'unknown',
                    'outcome': 'not_started', 'model_observation': model_observation(
                        stage=check_stage, elapsed=time.monotonic()-check_clock)})
                raise
            model=args.model;effort=args.effort
        else:require(args.command in t['验证命令'],'测试命令必须在已确认任务中')
        require(5<=args.timeout<=3600,'单次超时范围 5–3600 秒')
        context = dispatch_context(f, t, args.phase, repo, plan, pv, history)
        channel = 'shell' if args.phase == 'test' else 'codex-cli'
        record = attempt_record(f, args, t, repo, sv, pv, problem, prev, channel, selection)
        attempt, git_before = record['attempt_id'], record['git_before']
        e = f/'evidence'/attempt
        e.mkdir(parents=True)
        record.update(context, resume_run=args.resume, model=model, reasoning_effort=effort,
                      model_reason=args.why, catalog=catalog, command=args.command if args.phase=='test' else None,
                      pgid=None)
        if args.phase == 'test' and '验证范围' in t:
            record['test_context'] = test_contexts(f, t, args.command)[args.command]
        put(e/'result.json',record)
        update_task(f,t['id'],状态='测试中' if args.phase in ('test','review') else '开发中',下一步=args.phase+' 执行中',阻塞='无',最近执行=attempt)
        native_inputs={'feature':str(f.relative_to(ROOT)),'task_id':t['id'],'problem_id':problem,'phase':args.phase,'attempt_id':attempt,'plan_version':pv,'spec_version':sv,'code_dir':str(repo),'selected_model':model or '', 'model_reason':args.why or '', 'test_command':args.command or '', 'prompt':phase_prompt(f,t,args.phase,problem,context), 'previous_run_id':(prev or {}).get('run_id','') or ''}
        step={'id':'work','timeout':args.timeout+30}
        if args.phase=='test':step.update(type='shell',run='{{ inputs.test_command }}')
        else:step.update(type='prompt',integration='codex',model='{{ inputs.selected_model }}',prompt='{{ inputs.prompt }}',capture=True,capture_max_bytes=120000)
        # Native shell runs at the center; use an explicit cwd with shell-quoted fixed path.
        if args.phase=='test':step['run']='cd '+shlex.quote(str(repo))+' && {{ inputs.test_command }}'
        definition={'schema_version':'1.0','workflow':{'id':'scoped-task','name':'Scoped task'},'inputs':{k:{'type':'string','default':v} for k,v in native_inputs.items()},'steps':[step]}
        flow=e/'workflow.yml';atomic(flow,yaml.safe_dump(definition,allow_unicode=True,sort_keys=False))
        specify=Path(sys.executable).with_name('specify');require(specify.is_file(),'请使用项目 .venv/bin/python 运行')
        command=[str(specify),'workflow','resume',args.resume,'--json'] if args.resume else [str(specify),'workflow','run',str(flow),'--json']
        for k,v in native_inputs.items():command+=['-i',k+'='+v]
        env = os.environ.copy()
        env['SPECIFY_FEATURE_DIRECTORY'] = str(f.relative_to(ROOT))
        message_file = e/'last-message.txt'
        if args.phase != 'test':
            env['PATH'] = str(Path(codex()).parent) + os.pathsep + env.get('PATH','')
            sandbox = 'read-only' if args.phase == 'review' else 'workspace-write'
            extra = ['--ephemeral', '--skip-git-repo-check', '--sandbox', sandbox, '-C', str(repo),
                     '--json', '--output-last-message', str(message_file)]
            if catalog and catalog.get('provider'):
                extra += ['-c','model_provider='+json.dumps(catalog['provider'])]
            if effort:
                extra += ['-c','model_reasoning_effort='+json.dumps(effort)]
            env['SPECKIT_INTEGRATION_CODEX_EXTRA_ARGS'] = shlex.join(extra)
        protected=protected_files(f)
        call_clock = time.monotonic()
        response_received, diagnostic, observation_stage = False, '', 'execution'
        try:
            # The child cannot dispatch before its process identity is durable.
            ready=e/'launch-ready'
            launcher='import os,sys,time; from pathlib import Path; p=Path(sys.argv[1]); deadline=time.monotonic()+5\nwhile not p.exists() and time.monotonic()<deadline: time.sleep(.02)\nif not p.exists(): sys.exit(75)\nos.execv(sys.argv[2],sys.argv[2:])'
            proc=subprocess.Popen([sys.executable,'-c',launcher,str(ready),*command],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True,pass_fds=(lease.fileno(),))
            record['pgid']=proc.pid;put(e/'result.json',record);atomic(ready,'ready\n')
            try:stdout,stderr=proc.communicate(timeout=args.timeout)
            except subprocess.TimeoutExpired:
                observation_stage = 'timeout'
                stop_group(proc);stdout,stderr=proc.communicate();raise FlowError('本次执行超时，进程组已停止；结果未知，需核对接续')
            try:native=json.loads(stdout)
            except ValueError:raise FlowError('原生执行没有返回完整结果，需核对')
            record['run_id']=native.get('run_id');require(record['run_id'],'缺少原生 run_id')
            state=read(ROOT/'.specify/workflows/runs'/record['run_id']/'state.json')
            output=state.get('step_results',{}).get('work',{}).get('output',{})
            stopped = output.get('interrupted') or output.get('timed_out') or output.get('exit_code') in (130, -2, -15)
            if stopped:observation_stage = 'timeout' if output.get('timed_out') else 'interrupted'
            response_received = not stopped and proc.returncode==0 and native.get('status')=='completed' and output.get('exit_code')==0
            record['process_succeeded'] = response_received
            diagnostic = model_diagnostics(str(output.get('stdout', '')))
            response_text = message_file.read_text() if args.phase != 'test' and message_file.is_file() else str(output.get('stdout', ''))
            require(not alive_group(proc.pid),'原生进程已返回但子进程仍活跃；不能判完成')
            record['git_after']=git_snapshot(repo)
            outside=changed_outside(git_before,record['git_after'],t['范围'])
            require(not outside,'执行改动越出已确认任务范围：'+','.join(outside))
            require(git_before['head']==record['git_after']['head'],'执行者改变了 Git HEAD，需核对')
            untouched=protected_files(f)==protected and versions(f)==(sv,pv)
            require(untouched,'执行者修改了需求中心文档，必须核对，不能自动完成')
            feature_branches(f, document(f/'spec.md')[0], tasks(f), configured_repos())
            passed=response_received
            record.update(outcome='passed' if passed else 'failed',native_status=native.get('status'),summary=response_text[-24000:],error=None if passed else native.get('error','原生步骤未成功'))
            if args.phase == 'implement' and passed:
                status = implementation_result(response_text)
                record['delivery_status'] = status
                if status != 'delivered':
                    record.update(outcome='failed', error='实施未交付：'+status+'，先核对本轮摘要和现场')
            if args.phase=='test':record['test_output']=str(output.get('stdout',''))[-24000:]+'\n'+str(output.get('stderr',''))[-24000:]
            if args.phase=='review' and passed:
                record_review(record, t, response_text)
        except (Exception,KeyboardInterrupt) as exc:
            if 'proc' in locals():stop_group(proc)
            record.update(outcome='unknown',error=str(exc))
        if not record.get('run_id'):
            candidates=[]
            for ip in (ROOT/'.specify/workflows/runs').glob('*/inputs.json'):
                try:
                    if read(ip).get('inputs',{}).get('attempt_id')==attempt:candidates.append(ip.parent.name)
                except (OSError,ValueError):pass
            if len(candidates)==1:record['run_id']=candidates[0]
        record.update(finished_at=now(),after_context=context_version(f,repo,t),after_feature_context=feature_context(f))
        if 'test_context' in record:
            record['after_test_context'] = test_contexts(f, t, args.command)[args.command]
            if (record['outcome'] == 'passed'
                    and (record['test_context'] != record['after_test_context']
                         or record['feature_context'] != record['after_feature_context']
                         or record['git_before'] != record.get('git_after'))):
                record.update(outcome='unknown', error='测试期间代码或验证输入发生变化，核对后重新验证')
        if args.phase != 'test':
            record['model_observation'] = model_observation(diagnostic,
                response_received=response_received, stage=observation_stage,
                elapsed=time.monotonic()-call_clock)
        record['progress']=record['outcome']=='passed' and args.phase in ('test','review')
        put(e/'result.json',record)
        if record['outcome']=='passed':update_task(f,t['id'],状态='测试中',下一步='核对结果并完成任务，或继续必要验证',阻塞='无',证据=t['证据']+[str((e/'result.json').relative_to(f))])
        else:update_task(f,t['id'],状态='异常',下一步='核对记录后修复/接续',阻塞=record.get('error') or '执行失败',证据=t['证据']+[str((e/'result.json').relative_to(f))])
        return {k:v for k,v in record.items() if k not in ('test_output','summary','review_files')}

def approval(args):
    f=feature(args.feature)
    with locked():
        if args.node=='combined':
            spec,plan,ts,_,sv,pv = validate(f)
            require(len(ts) == 1 and next(iter(ts.values())).get('风险') == '轻量',
                    '仅轻量需求可合并确认')
            require(args.quote.strip() and args.source.strip(), '确认必须有用户原话与来源')
            require(not plan.get('pending_decisions') and
                    not (set(spec.get('pending_decisions', {})) - {'combined'}),
                    '有其他待确认事项，先处理再合并确认')
            for name, field, version in [('spec.md','review_approval',sv), ('plan.md','plan_approval',pv)]:
                meta,body = document(f/name)
                meta[field] = {'version':version, 'quote':args.quote, 'source':args.source, 'at':now()}
                meta.pop('pending_decisions', None)
                write_document(f/name,meta,body)
            return {'node':'combined', 'spec_version':sv, 'plan_version':pv}
        if args.node=='review':
            meta,_=document(f/'spec.md')
            validate_spec(meta, configured_repos())
            sv=spec_version(f);pv=None
        else:
            validate(f,False);sv,pv=versions(f)
            sm,_=document(f/'spec.md');require(sm.get('review_approval',{}).get('version')==sv,'先确认需求/UI评审')
        p=f/('spec.md' if args.node=='review' else 'plan.md');meta,body=document(p)
        require(args.quote.strip() and args.source.strip(),'确认必须有用户原话与来源')
        meta['review_approval' if args.node=='review' else 'plan_approval']={'version':sv if args.node=='review' else pv,'quote':args.quote,'source':args.source,'at':now()}
        meta.pop('pending_decisions', None)
        write_document(p,meta,body)
    return {'node':args.node,'version':sv if args.node=='review' else pv}

def verify_task(t, history, version, feature_version=None, *, test_versions=None):
    state = delivery.verification(t, history, version, feature_version, test_versions=test_versions)
    require(state['delivery_status'] in (None, 'delivered'), t['id']+' 最近实施未交付，先核对并接续实施')
    require(state['tests_current'], t['id']+' 缺少当前版本测试通过结果 '+str(state['missing_commands']))
    require(state['aggregate_current'] is not False, '总体验证没有覆盖当前全部任务代码版本')
    require(state['latest_passed'], t['id']+' 最近执行仍有失败或未知结果')
    if t['独立检查']=='是':
        require(state['review_current'], t['id']+' 缺少当前版本独立检查通过结论')
    return state

def completed(args):
    f=feature(args.feature)
    with locked():
        spec,plan,ts,repos,sv,pv=validate(f,True);history=records(f)
        require(not any(d['outcome']=='pending' for d in history),'有未核对执行，不能完成')
        if args.task:
            require(args.task in ts,'任务不存在');t=ts[args.task];repo=repos[t['仓库']]
            require(t['状态'] != '等待用户', '任务等待用户决定；记录回复并更新状态后再完成')
            require(all(ts[x]['checked'] for x in t['依赖']),'依赖尚未完成')
            current=context_version(f,repo,t)
            verify_task(t,history,current,test_versions=test_contexts(f, t))
            changes = {}
            if '风险' in t:
                require(delivery.specific(getattr(args, 'acceptance', None)) and
                        delivery.specific(getattr(args, 'preserved', None)),
                        '主负责人需用 --acceptance 和 --preserved 说明验收与原行为保持证据')
                changes['验收记录'] = {'version': current, 'acceptance': args.acceptance,
                                      'preserved': args.preserved, 'at': now()}
            update_task(f,t['id'],状态='已完成',下一步='无',阻塞='无',**changes)
            return {'task':t['id'],'status':'已完成'}
        require(all(t['checked'] for t in ts.values()),'仍有未完成任务')
        finals=[t for t in ts.values() if '总体验证' in t['类型']]
        require(finals,'至少一项任务需包含总体验证职责，可与小任务合并')
        fc=feature_context(f)
        for t in ts.values():
            current=context_version(f,repos[t['仓库']],t)
            verify_task(t,history,current,fc,test_versions=test_contexts(f, t))
            if '风险' in t:
                proof = json.loads(t.get('验收记录','{}'))
                require(isinstance(proof,dict) and proof.get('version') == current and
                        all(delivery.specific(proof.get(k)) for k in ('acceptance','preserved')),
                        t['id']+' 缺少当前版本主负责人验收记录')
        spec['development_status']='已完成';spec['final_verification']={'at':now(),'tasks':list(ts),'plan_version':pv}
        _,body=document(f/'spec.md');write_document(f/'spec.md',spec,body)
        return {'feature':str(f.relative_to(ROOT)),'status':'已完成','release':spec.get('release','未上线'),
            '_notification_event':{'kind':'completed','source':str(f.relative_to(ROOT)),
                'key':'development-complete','version':digest(pv+fc),'title':f.name,
                'summary':'全部必需任务已完成，当前版本任务测试与总体验证通过。上线状态：'+str(spec.get('release','未上线')),
                'next':'在 Codex 查看实现摘要、测试证据及后续安排。'}}

def find_run(attempt):
    candidates=[]
    for ip in (ROOT/'.specify/workflows/runs').glob('*/inputs.json'):
        try:
            if read(ip).get('inputs',{}).get('attempt_id')==attempt:candidates.append(ip.parent.name)
        except (OSError,ValueError):pass
    require(len(candidates)<=1,'同一执行对应多个原生run，必须人工核对')
    return candidates[0] if candidates else None

def settle(args):
    f=feature(args.feature)
    p=attempt_path(f,args.attempt)
    with locked(closing=p):
        d=read(p)
        require(d['attempt_id']==args.attempt and not d.get('settled_at'), '批次不匹配或已核对')
        require(d['outcome'] in ('pending','unknown'),'仅核对未正常结束的批次')
        require(not alive_group(d.get('pgid')),'旧进程组仍活跃，禁止接手')
        require(args.evidence and args.reason,'接续需要现场核对依据与下一步')
        proof=(f/args.evidence).resolve();require(proof.is_relative_to(f) and proof.is_file(),'现场核对依据必须是本需求文件')
        if is_direct(d):
            require(getattr(args,'stopped_owner',None) == d['owner'], '必须确认原主会话及其子进程已停止')
            if current_owner() != d['owner']:
                boot = boot_identity()
                require(boot and d.get('boot') and boot != d['boot'],
                        '无法独立确认原主会话停止，请原会话核对后释放占用')
            require(delivery.local_proof(f,args.evidence) and proof != p and delivery.specific(args.reason),
                    '需在 evidence 内单独记录会话停止和现场核对依据')
            recovery = read(proof)
            require(isinstance(recovery,dict) and recovery.get('attempt_id') == args.attempt
                    and recovery.get('owner') == d['owner'] and recovery.get('stopped') is True
                    and all(delivery.specific(recovery.get(key)) for key in ('stop_evidence','workspace')),
                    '恢复依据必须对应当前批次，明确执行者停止依据及现场差异')
            d.update(settled_by=current_owner(), stopped_owner=d['owner'], recovery_hash=file_hash(proof))
            # A changed document can be the very reason for recovery. Never overwrite it.
            if d['protected'] != protected_files(f):
                d.update(outcome='unknown',settled_at=now(),recovery_evidence=args.evidence,recovery_reason=args.reason)
                put(p,d)
                return {'settled':args.attempt,'next':'需求文件已变化，保留现场，核对任务状态与确认后再接续'}
        elif not d.get('run_id'):
            d['run_id']=find_run(d['attempt_id'])
        d.update(outcome='unknown',settled_at=now(),recovery_evidence=str(proof.relative_to(f)),recovery_reason=args.reason)
        put(p,d);update_task(f,d['task_id'],状态='异常',下一步=args.reason,阻塞='上次执行未正常结束，结果未知')
        return {'settled':args.attempt,'next':'使用 --previous 保持任务/问题身份，新建剩余阶段运行'}

def assess(args):
    f=feature(args.feature)
    with locked():
        p=attempt_path(f,args.attempt);d=read(p)
        require(d['outcome']!='pending','先核对执行是否结束')
        proof=(f/args.evidence).resolve();require(proof.is_relative_to(f) and proof.is_file(),'需本需求内可读证据')
        require(args.reason.strip(),'需说明证据带来的实质进展')
        d.update(progress=True,progress_reason=args.reason,progress_evidence=str(proof.relative_to(f)))
        put(p,d);return {'assessed':args.attempt,'progress':True}

def attention_event(f, args, version, key):
    return {'kind': 'attention', 'source': str(f.relative_to(ROOT)),
            'key': key, 'version': version, 'title': f.name,
            'summary': args.summary.strip(), 'next': args.next.strip(), 'thread': args.thread}

def request_decision(args):
    f = feature(args.feature)
    key = args.key.strip()
    summary, next_step = args.summary.strip(), args.next.strip()
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', key), '需要稳定的问题标识（字母、数字、点、下划线或连字符）')
    require(summary and next_step, '需要问题摘要和用户要处理的事项')
    target = args.target
    with locked():
        if target in ('review', 'plan'):
            path = f/('spec.md' if target == 'review' else 'plan.md')
            version = spec_version(f)
            if target == 'plan':
                version = plan_version(f, version)
            meta, body = document(path)
            approval = meta.get('review_approval' if target == 'review' else 'plan_approval', {})
            require(approval.get('version') != version, '当前版本已经确认；先把需要重新确认的实质变更写入文档')
            pending = meta.setdefault('pending_decisions', {})
            entry = {'version': version, 'summary': summary, 'next': next_step}
            if pending.get(key) != entry:
                pending[key] = entry
                write_document(path, meta, body)
        else:
            require(re.fullmatch(r'T\d+', target), '确认位置必须是 review、plan 或任务 ID')
            require(len(summary.splitlines()) == len(next_step.splitlines()) == 1, '任务的摘要和下一步必须各为一行')
            task = tasks(f).get(target)
            require(task and not task['checked'], '任务不存在或已完成')
            require(task['状态'] != '等待用户' or task.get('待确认标识') == key,
                    '任务已有未回答的问题；先处理原待确认事项，不能覆盖为另一问题')
            version = versions(f)[1]
            if (task['状态'], task.get('待确认标识'), task['阻塞'], task['下一步']) != ('等待用户', key, summary, next_step):
                update_task(f, target, 状态='等待用户', 待确认标识=key, 阻塞=summary, 下一步=next_step)
            key = f'{target}:{key}'
        event = attention_event(f, args, version, key)
    notification = notify.deliver(event, root=ROOT)
    return {'target': target, 'status': '等待用户', 'version': version, 'notification': notification}

def notify_attention(args):
    f=feature(args.feature)
    require(args.key.strip() and args.summary.strip() and args.next.strip(), '通知需要稳定问题标识、摘要与下一步')
    # Review can happen before plan/tasks exist. Version the available authoritative material.
    with locked():
        version=versions(f)[1] if (f/'plan.md').is_file() and (f/'tasks.md').is_file() else spec_version(f)
        event = attention_event(f, args, version, args.key.strip())
    return notify.deliver(event,root=ROOT,dry_run=args.dry_run)

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    v=sub.add_parser('check');v.add_argument('feature');v.add_argument('--execution',action='store_true')
    pb=sub.add_parser('prepare-branches', help='从最新远端基线创建并核对本地需求分支');pb.add_argument('feature');pb.add_argument('--worktree',action='store_true',help='在独立 git worktree 中创建需求分支，避免影响主目录')
    sub.add_parser('models')
    a=sub.add_parser('model-report', help='只读汇总执行通道与模型的调用观测')
    a.add_argument('--since', help='包含此带时区 ISO 时间之后的观测')
    a.add_argument('--until', help='不包含此带时区 ISO 时间及之后的观测')
    a=sub.add_parser('approve');a.add_argument('feature');a.add_argument('node',choices=['review','plan','combined']);a.add_argument('--quote',required=True);a.add_argument('--source',required=True)
    a=sub.add_parser('select-model', help='记录使用方对任务阶段的模型选择，不代用户作决定')
    a.add_argument('feature');a.add_argument('task');a.add_argument('--phase',choices=['implement','review'],required=True)
    a.add_argument('--channel',required=True);a.add_argument('--model',required=True);a.add_argument('--effort')
    a.add_argument('--quote',required=True);a.add_argument('--source',required=True)
    a.add_argument('--also',action='append',default=[],metavar='Txxx:phase',help='同一用户答复明确覆盖的其他任务阶段，可重复')
    a=sub.add_parser('run');a.add_argument('feature');a.add_argument('task');a.add_argument('--phase',choices=['implement','test','review'],required=True);a.add_argument('--problem');a.add_argument('--model');a.add_argument('--effort');a.add_argument('--why');a.add_argument('--command');a.add_argument('--timeout',type=int,default=300);a.add_argument('--resume');a.add_argument('--previous');
    for name in ('repair','upgrade','replan'):a.add_argument('--'+name,action='store_true')
    a=sub.add_parser('direct-start', help='按已确认入口开始实施或独立检查')
    a.add_argument('feature');a.add_argument('task')
    a.add_argument('--channel', default='main-session')
    a.add_argument('--phase', choices=['implement','review'], default='implement')
    a.add_argument('--model', required=True);a.add_argument('--effort');a.add_argument('--previous');a.add_argument('--problem')
    for name in ('repair','upgrade','replan'):a.add_argument('--'+name,action='store_true')
    a=sub.add_parser('direct-end', help='原执行会话核对变更并结束本批次')
    a.add_argument('feature');a.add_argument('attempt')
    a.add_argument('--status', required=True, choices=['delivered','blocked','waiting','unknown'])
    a.add_argument('--summary', required=True, help='实施摘要、停止原因或独立检查结论 JSON')
    a.add_argument('--changes', required=True, help='相对路径到预期 SHA-256 的 JSON 对象，删除用 missing')
    a=sub.add_parser('complete');a.add_argument('feature');a.add_argument('--task');a.add_argument('--thread',default='')
    a.add_argument('--acceptance', help='主负责人对验收标准的核验结果与依据')
    a.add_argument('--preserved', help='主负责人对原有行为的核验结果与依据')
    a=sub.add_parser('request-decision', help='写入待确认事项并发送飞书提醒')
    a.add_argument('feature');a.add_argument('target', metavar='review|plan|Txxx')
    a.add_argument('--key', required=True);a.add_argument('--summary', required=True)
    a.add_argument('--next', required=True);a.add_argument('--thread', default='')
    a=sub.add_parser('notify',help='保存原生待确认/停止记录后，显式通知用户介入')
    a.add_argument('feature');a.add_argument('--key',required=True);a.add_argument('--summary',required=True)
    a.add_argument('--next',required=True);a.add_argument('--thread',default='');a.add_argument('--dry-run',action='store_true')
    for name in ('settle','assess'):
        a=sub.add_parser(name);a.add_argument('feature');a.add_argument('attempt');a.add_argument('--evidence',required=True);a.add_argument('--reason',required=True)
    # settle is the only recovery path for an interrupted direct writer.
    sub.choices['settle'].add_argument('--stopped-owner', help='已核实停止的原主会话标识')
    a=sub.add_parser('note');a.add_argument('feature');a.add_argument('task');a.add_argument('--status',choices=sorted(STATUSES-{'已完成', '等待用户'}),required=True,help='等待用户请用 request-decision');a.add_argument('--next',required=True);a.add_argument('--reason',default='无')
    args=p.parse_args()
    if args.action=='models':
        items,meta=discover();result={**meta,'models':[{k:m.get(k) for k in ('slug','display_name','visibility','supported_reasoning_levels','input_modalities')} for m in items if m.get('visibility')=='list']}
    elif args.action=='model-report':result=model_report(args)
    elif args.action=='prepare-branches':result=prepare_branches(feature(args.feature), worktree=args.worktree)
    elif args.action=='check':
        f=feature(args.feature);s,pl,ts,r,sv,pv=validate(f,args.execution);result={'feature':args.feature,'tasks':{k:{x:v[x] for x in ('title','状态','下一步','阻塞')} for k,v in ts.items()},'spec_version':sv,'plan_version':pv}
        history = records(f)
        fc = feature_context(f)
        for key, t in ts.items():
            state = delivery.verification(t, history, context_version(f, r[t['仓库']], t), fc,
                                          test_versions=test_contexts(f, t))
            result['tasks'][key].update(风险=t.get('风险','旧版'), 独立检查=t['独立检查'],
                                        verification=state, lessons=delivery.lessons(ROOT,f,t))
    elif args.action=='approve':result=approval(args)
    elif args.action=='select-model':result=select_model(args)
    elif args.action=='direct-start':result=start_direct(args)
    elif args.action=='direct-end':result=finish_direct(args)
    elif args.action=='run':result=execute(args)
    elif args.action=='complete':
        result=completed(args)
        if not args.task:
            event=result.pop('_notification_event');event['thread']=args.thread
            result['notification']=notify.deliver(event,root=ROOT)
    elif args.action=='request-decision':result=request_decision(args)
    elif args.action=='notify':result={'notification':notify_attention(args)}
    elif args.action=='settle':result=settle(args)
    elif args.action=='assess':result=assess(args)
    else:
        with locked():update_task(feature(args.feature),args.task,状态=args.status,下一步=args.next,阻塞=args.reason)
        result={'task':args.task,'status':args.status}
    print(json.dumps(result,ensure_ascii=False,indent=2,default=str))
    return 1 if result.get('outcome') in ('failed','unknown') else 0
if __name__=='__main__':
    try:sys.exit(main())
    except (FlowError,OSError,ValueError,KeyError,yaml.YAMLError) as e:
        print(json.dumps({'blocked':str(e)},ensure_ascii=False),file=sys.stderr);sys.exit(2)
