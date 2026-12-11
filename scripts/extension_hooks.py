#!/usr/bin/env python3
"""Resolve unconditional Spec Kit extension hooks for the current agent session."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml
from specify_cli.extensions import HookExecutor


def inspect_hooks(project_root: Path, event: str) -> dict:
    executor = HookExecutor(project_root)
    configuration = project_root / '.specify' / 'extensions.yml'
    try:
        raw = configuration.read_text(encoding='utf-8')
    except FileNotFoundError:
        return {'status': 'absent', 'message': '', 'hooks': []}
    except (OSError, UnicodeError) as error:
        return invalid_config(error)

    try:
        config = yaml.safe_load(raw)
        if config is None:
            config = {}
        if not isinstance(config, dict):
            raise ValueError('配置必须为 YAML 对象')
        events = config.get('hooks', {})
        if not isinstance(events, dict):
            raise ValueError('hooks 必须为对象')
        items = events.get(event, [])
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(f'hooks.{event} 必须为对象列表')
        enabled = [item for item in items if item.get('enabled') is not False]
        ready = [item for item in enabled if item.get('condition') in (None, '')]
        for item in ready:
            command = item.get('command')
            if not isinstance(command, str) or not command.strip():
                raise ValueError(f'hooks.{event} 的启用钩子必须指定 command')
            if not isinstance(item.get('optional', True), bool):
                raise ValueError(f'hooks.{event} 的 optional 必须为布尔值')
    except (ValueError, yaml.YAMLError) as error:
        return invalid_config(error)

    return {
        'status': 'ready' if ready else 'empty',
        'message': executor.format_hook_message(event, ready),
        'hooks': [executor.execute_hook(item) for item in ready],
    }


def invalid_config(error: Exception) -> dict:
    return {
        'status': 'invalid',
        'message': f'无法读取 .specify/extensions.yml：{error}。未检查任何扩展钩子，包括必需钩子。',
        'hooks': [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('event', help='例如 before_plan 或 after_tasks')
    parser.add_argument('--project-root', type=Path, default=Path.cwd())
    args = parser.parse_args()
    result = inspect_hooks(args.project_root.resolve(), args.event)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
