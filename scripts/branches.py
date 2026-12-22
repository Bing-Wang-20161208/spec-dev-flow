"""Prepare local feature branches once and verify their recorded Git base on resume."""
from pathlib import Path
import json
import re
import subprocess

from delivery import FlowError, require


def git(repo, *args, error=None):
    try:
        result = subprocess.run(['git', '-C', str(repo), *args], capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=90)
    except subprocess.TimeoutExpired:
        raise FlowError(f'{repo.name} git {args[0]} 超时，先核对现场') from None
    require(result.returncode == 0, f'{repo.name} ' + (error or f'git {args[0]} 失败，先核对现场'))
    return result.stdout.decode().strip()


def require_clean(repo):
    require(not git(repo, 'status', '--porcelain=v1', '--untracked-files=all'),
            f'{repo.name} 工作区有改动，未切换分支')


def check_current(repo, record):
    branch = record['branch']
    require(git(repo, 'symbolic-ref', '-q', 'HEAD', error='HEAD 未绑定本地分支') == 'refs/heads/' + branch,
            f'{repo.name} 请先核对并切回需求分支 {branch}')
    commit = record.get('commit')
    require(isinstance(commit, str) and re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', commit),
            '需求分支基线提交记录无效')
    git(repo, 'merge-base', '--is-ancestor', commit, 'HEAD', error='当前分支不包含已记录的基线提交')


def workspace(feature, repos):
    path = feature/'evidence'/'branches.json'
    if not path.is_file() or path.resolve() != path:
        return dict(repos)
    try:
        records = json.loads(path.read_text())
    except (OSError, ValueError):
        return dict(repos)
    if not isinstance(records, dict):
        return dict(repos)
    resolved = dict(repos)
    for alias, repo in repos.items():
        record = records.get(alias)
        if isinstance(record, dict) and isinstance(record.get('worktree'), str) and record['worktree'].strip():
            resolved[alias] = Path(record['worktree']).resolve()
    return resolved


def ensure(feature, targets, bases, *, save=None, worktree=False):
    """Without a save callback this is strictly a local check, including for retries."""
    path = feature/'evidence'/'branches.json'
    require(path.resolve() == path, '分支证据不能通过软链接转移')
    require(isinstance(bases, dict), 'branch_bases 必须为仓库别名到分支名的映射')
    records = json.loads(path.read_text()) if path.exists() else {}
    require(isinstance(records, dict), '分支证据无效')
    require(len(set(targets.values())) == len(targets), '多个仓库别名指向相同目录，先核对配置')
    branch = 'codex/' + feature.name
    pending = {}
    for alias, repo in targets.items():
        base = bases.get(alias, 'develop')
        require(isinstance(base, str) and base and not base.startswith('-'), f'{alias} 基线分支配置无效')
        expected = dict(repo=str(repo), branch=branch, base='origin/' + base)
        require(save is not None or alias in records, f'{alias} 缺少需求分支证据，请先运行 prepare-branches')
        require(Path(git(repo, 'rev-parse', '--show-toplevel')).resolve() == repo,
                f'{alias} 代码目录必须是独立 Git 仓库')
        if alias in records:
            record = records[alias]
            require(isinstance(record, dict) and all(record.get(k) == v for k, v in expected.items()),
                    f'{alias} 仓库、需求分支或基线配置已变化，先核对分支证据')
            wt_raw = record.get('worktree')
            if wt_raw is not None:
                require(isinstance(wt_raw, str) and wt_raw.strip(), f'{alias} worktree 路径配置无效')
                wt = Path(wt_raw).resolve()
                require(wt.is_dir(), f'{alias} worktree 目录不存在：{wt}')
                require(Path(git(wt, 'rev-parse', '--show-toplevel')).resolve() == wt,
                        f'{alias} worktree 必须是独立 Git 工作树')
                check_current(wt, record)
            else:
                check_current(repo, record)
            continue
        git(repo, 'check-ref-format', '--branch', branch)
        git(repo, 'check-ref-format', 'refs/heads/' + base)
        if worktree:
            wt = (repo.parent / f'{repo.name}-wt-{feature.name}').resolve()
            require(not wt.exists(), f'{alias} 目标 worktree 已存在：{wt}，不能自动覆盖')
            expected['worktree'] = str(wt)
        else:
            require_clean(repo)
        require(not git(repo, 'branch', '--list', branch), f'{alias} 已有同名分支 {branch}，不能自动接管')
        pending[alias] = expected

    # Resolve every remote before switching the first repository. Never fall back to a cached ref.
    for alias, record in pending.items():
        repo = targets[alias]
        base = record['base'].removeprefix('origin/')
        ref = 'refs/remotes/' + record['base']
        git(repo, 'fetch', '--no-tags', 'origin', f'refs/heads/{base}:{ref}',
            error=f'无法拉取 origin/{base}，请核对远端分支、网络和权限')
        record['commit'] = git(repo, 'rev-parse', '--verify', ref + '^{commit}')

    for alias, record in pending.items():
        repo = targets[alias]
        if 'worktree' in record:
            wt = Path(record['worktree']).resolve()
            require(not wt.exists(), f'{alias} 目标 worktree 已存在：{wt}，不能自动覆盖')
            git(repo, 'worktree', 'add', '--no-track', '-b', branch, str(wt), record['commit'])
            require(git(wt, 'rev-parse', 'HEAD') == record['commit'], f'{alias} 新分支起点与远端基线不一致')
            check_current(wt, record)
        else:
            require_clean(repo)
            git(repo, 'switch', '--no-overwrite-ignore', '--no-track', '-c', branch, record['commit'])
            require(git(repo, 'rev-parse', 'HEAD') == record['commit'], f'{alias} 新分支起点与远端基线不一致')
            check_current(repo, record)
        records[alias] = record
        save(path, records)
    return {alias: records[alias] for alias in targets}
