#!/usr/bin/env python3
"""Project-scoped lifecycle journal; never treats a turn ending as task completion."""
import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
import sys
from datetime import datetime, timedelta

try:
    import fcntl

    def _lock_exclusive(lock_file):
        fcntl.flock(lock_file, fcntl.LOCK_EX)
except ImportError:  # Windows 无 fcntl：msvcrt 字节锁保护同一临界区
    import msvcrt

    def _lock_exclusive(lock_file):
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)

EVENTS = {'SessionStart', 'UserPromptSubmit', 'Stop', 'Interrupt', 'SessionEnd'}

# HANDOVER 瘦身阈值：启动提示与 --gc 共用，改一处即两处同步。
HANDOVER_GC_MAX_BYTES = 8192
HANDOVER_GC_MAX_LINES = 300


def resolve_project_root(start: Path, home: Path):
    """根解析契约（设计 §6.4）：从 start 逐级向上；每级先查 .agent-handoff.json 再查 .git；
    home 与文件系统根本身永不被当作项目。命中即返回该目录，未命中返回 None。"""
    d = start
    while True:
        if d == home or d == d.parent:
            return None
        if (d / '.agent-handoff.json').is_file():
            return d
        if (d / '.git').exists():
            return d
        d = d.parent


def atomic_json(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, path)


def load_config(path: Path):
    """宽容读取：v1/v2 均有效，多余键保留；返回 (settings, None) 或 (None, 具体错误消息)。"""
    if not path.is_file():
        return None, f'配置文件不存在：{path.name}'
    try:
        settings = json.loads(path.read_text())
    except ValueError:
        return None, '配置不是合法 JSON，未做任何修改'
    if not isinstance(settings, dict):
        return None, '配置必须是 JSON 对象'
    if settings.get('version') not in (1, 2):
        return None, f"不支持的配置 version：{settings.get('version')!r}（仅支持 1 或 2）"
    if not isinstance(settings.get('enabled'), bool):
        return None, '配置缺少布尔型 enabled 字段'
    return settings, None


def write_config(root: Path, settings: dict) -> None:
    merged = dict(settings)
    merged['version'] = 2
    atomic_json(root / '.agent-handoff.json', merged)


def heartbeat_payload(pid, now: datetime) -> str:
    """单行 JSON：心跳为主，PID 仅附带（钩子进程短命，自身 PID 无判定价值）。"""
    return json.dumps({'heartbeat': now.isoformat(timespec='seconds'),
                       'pid': pid if isinstance(pid, int) else None}, ensure_ascii=False) + '\n'


def _lock_idle(lock: Path, now: datetime):
    """锁的闲置时长；空锁或无法解析返回 None（按陈旧处理）。"""
    try:
        lines = [line for line in lock.read_text().splitlines() if line.strip()]
        heartbeat = datetime.fromisoformat(json.loads(lines[-1])['heartbeat'])
        return now - heartbeat
    except (ValueError, IndexError, KeyError, TypeError):
        return None


def recover_orphans(runs_dir: Path, now: datetime, max_idle_minutes: int = 30):
    """心跳超时且未正常关闭的 run 标记中断并清锁；返回回收的 run_id 列表。"""
    recovered = []
    if not runs_dir.is_dir():
        return recovered
    for run in sorted(runs_dir.iterdir()):
        if not run.is_dir():
            continue
        lock, runtime_path = run / '.lock', run / 'runtime.json'
        if not lock.is_file() or not runtime_path.is_file():
            continue
        try:
            state = json.loads(runtime_path.read_text())
        except ValueError:
            continue
        if state.get('last_event') == 'SessionEnd':
            continue
        idle = _lock_idle(lock, now)
        if idle is not None and idle <= timedelta(minutes=max_idle_minutes):
            continue
        state.update(interrupted=True, runtime_status='已中断（孤儿回收），待接手',
                     updated_at=now.isoformat(timespec='seconds'),
                     orphan_recovered_at=now.isoformat(timespec='seconds'))
        atomic_json(runtime_path, state)
        lock.unlink()
        recovered.append(state.get('run_id', run.name))
    return recovered


AGENTS_SECTION_MARKER = '## 多 Agent 交接'


def _templates_dir() -> Path:
    """模板目录：随资产分发（本文件位于 templates/scripts/ 之下，上一级即 templates）。"""
    return Path(__file__).resolve().parent.parent


def cmd_enable(root: Path) -> int:
    config_path = root / '.agent-handoff.json'
    if config_path.is_file():
        settings, err = load_config(config_path)
        if settings is None:
            print(err)
            print('未修改任何文件；请先修复或确认该配置后再启用。')
            return 2
    else:
        settings = {}  # 全新项目：缺失不等于损坏，按默认开启
    settings['enabled'] = True
    write_config(root, settings)
    changed = ['.agent-handoff.json（version 2，enabled: true）']
    agents_md = root / 'AGENTS.md'
    current = agents_md.read_text() if agents_md.is_file() else ''
    if AGENTS_SECTION_MARKER not in current:
        with agents_md.open('a') as f:
            if current and not current.endswith('\n'):
                f.write('\n')
            f.write((_templates_dir() / 'AGENTS.section.md').read_text())
        changed.append('AGENTS.md（追加「多 Agent 交接」段）')
    handover = root / 'HANDOVER.md'
    if not handover.exists():
        handover.write_text((_templates_dir() / 'HANDOVER.md').read_text())
        changed.append('HANDOVER.md（新建模板）')
    print('已启用项目交接。变更：')
    for line in changed:
        print(f'- {line}')
    print(f'验证：python3 {Path(__file__).resolve()} --doctor')
    return 0


def cmd_disable(root: Path) -> int:
    settings, err = load_config(root / '.agent-handoff.json')
    if settings is None:
        print(err)
        print('未修改任何文件。')
        return 2
    settings['enabled'] = False
    write_config(root, settings)
    print('已关闭项目交接：.agent-handoff.json enabled=false。')
    print('保留：AGENTS.md 交接段、HANDOVER.md、docs/execution/ 运行记录（均未删除）。')
    print('彻底移除：删除 .agent-handoff.json 与 docs/execution/，并自行删去 AGENTS.md 交接段。')
    return 0


def _git_head(root: Path) -> str:
    try:
        out = subprocess.run(['git', '-C', str(root), 'rev-parse', '--short', 'HEAD'],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else '-'
    except Exception:
        return '-'


def _run_state(run: Path) -> dict:
    try:
        return json.loads((run / 'runtime.json').read_text())
    except (OSError, ValueError):
        return {}


def _handover_note(run: Path) -> str:
    """被归档 run 的一句话摘要：handover.md 第一个非标题非空行，截 80 字。"""
    try:
        for line in (run / 'handover.md').read_text().splitlines():
            s = line.strip()
            if s and not s.startswith('#'):
                return s[:80]
    except OSError:
        pass
    return '-'


def _rotate_runs(runs_dir: Path, keep_per_agent: int, min_per_agent: int,
                 index_max_lines: int, head: str) -> int:
    if not runs_dir.is_dir():
        return 0
    by_agent = {}
    for run in runs_dir.iterdir():
        if run.is_dir() and run.name != 'archive':
            by_agent.setdefault(run.name.split('-', 1)[0], []).append(run)
    archived, index_lines = 0, []
    for agent, dirs in by_agent.items():
        if len(dirs) <= keep_per_agent:
            continue
        dirs.sort(key=lambda d: _run_state(d).get('started_at', ''))
        droppable = len(dirs) - keep_per_agent
        allowed = droppable if len(dirs) - droppable >= min_per_agent \
            else max(len(dirs) - min_per_agent, 0)
        for run in dirs[:allowed]:
            state = _run_state(run)
            flag = '[中断] ' if state.get('interrupted') else ''
            index_lines.append(
                f"- {flag}{state.get('started_at', '-')} | {state.get('agent', agent)} | "
                f"{state.get('session_id', '-')} | {head} | {_handover_note(run)}")
            shutil.rmtree(run, ignore_errors=True)
            archived += 1
    if index_lines:
        archive_dir = runs_dir / 'archive'
        archive_dir.mkdir(parents=True, exist_ok=True)
        index = archive_dir / 'index.md'
        old = index.read_text().splitlines() if index.is_file() else []
        index.write_text('\n'.join((old + index_lines)[-index_max_lines:]) + '\n')
    return archived


def _compact_handover(root: Path, max_bytes: int, max_lines: int, keep_sections: int) -> str:
    handover = root / 'HANDOVER.md'
    if not handover.is_file():
        return ''
    text = handover.read_text()
    if len(text.encode()) <= max_bytes and len(text.splitlines()) <= max_lines:
        return ''
    preamble, sections, current = [], [], None
    for line in text.splitlines(keepends=True):
        if line.startswith('## '):
            current = [line]
            sections.append(current)
        elif current is None:
            preamble.append(line)
        else:
            current.append(line)
    if len(sections) <= keep_sections:
        return ''  # 无小节结构或小节太少：遗留内容一字不动
    moved, kept = sections[:-keep_sections], sections[-keep_sections:]
    archive_dir = root / 'docs' / 'execution' / 'handoff-archive'
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive = archive_dir / (datetime.now().astimezone().strftime('%Y%m%d-%H%M%S') + '.md')
    archive.write_text('# 历史交接小节（--gc 归档）\n\n' + ''.join(''.join(s) for s in moved))
    pointer = (f'\n- 已归档 {len(moved)} 个历史小节：'
               f'docs/execution/handoff-archive/{archive.name}（agent 默认不读）\n')
    handover.write_text(''.join(preamble) + ''.join(''.join(s) for s in kept) + pointer)
    return archive.name


def _dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob('*') if f.is_file()) if path.is_dir() else 0


def _count_runs(runs_dir: Path) -> int:
    return sum(1 for d in runs_dir.iterdir()
               if d.is_dir() and d.name != 'archive') if runs_dir.is_dir() else 0


KIMI_HOOK_BEGIN = '# >>> project-handoff:kimi-hooks:v1 >>>'
KIMI_HOOK_END = '# <<< project-handoff:kimi-hooks:v1 <<<'
KIMI_EVENTS = ('SessionStart', 'UserPromptSubmit', 'Stop', 'Interrupt', 'SessionEnd')


def _kimi_config_path() -> Path:
    configured = os.environ.get('KIMI_CODE_HOME')
    base = Path(configured).expanduser() if configured else Path.home() / '.kimi-code'
    return base / 'config.toml'


def _read_kimi_config(path: Path) -> str:
    return path.read_bytes().decode('utf-8') if path.is_file() else ''


def _kimi_managed_bounds(text: str):
    begins, ends = text.count(KIMI_HOOK_BEGIN), text.count(KIMI_HOOK_END)
    if begins != ends or begins > 1:
        raise ValueError('配置冲突：Kimi Hooks 受管标记不完整或重复')
    if begins == 0:
        return None
    start = text.index(KIMI_HOOK_BEGIN)
    close = text.index(KIMI_HOOK_END)
    if close < start:
        raise ValueError('配置冲突：Kimi Hooks 受管标记顺序错误')
    end = close + len(KIMI_HOOK_END)
    if text[end:end + 2] == '\r\n':
        end += 2
    elif text[end:end + 1] == '\n':
        end += 1
    return start, end


def _kimi_command_value(line: str):
    stripped = line.strip()
    if not stripped.startswith('command'):
        return None
    assignment = stripped[len('command'):].lstrip()
    if not assignment.startswith('='):
        return None
    raw = assignment[1:].strip()
    try:
        value = json.loads(raw)
    except ValueError:
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {'"', "'"}:
            raw = raw[1:-1]
        return raw if 'agent_hook.py' in raw and 'Kimi' in raw else None
    return value if isinstance(value, str) else None


def _kimi_command_is_ours(command: str) -> bool:
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if not any(token.endswith('agent_hook.py') for token in tokens):
        return False
    return '--agent=Kimi' in tokens or any(
        token == '--agent' and index + 1 < len(tokens) and tokens[index + 1] == 'Kimi'
        for index, token in enumerate(tokens)
    )


def _has_unmanaged_kimi_command(text: str) -> bool:
    for line in text.splitlines():
        if line.lstrip().startswith('#'):
            continue
        command = _kimi_command_value(line)
        if command is not None and _kimi_command_is_ours(command):
            return True
    return False


def _kimi_block_valid(block: str) -> bool:
    sections = block.split('[[hooks]]')
    if len(sections) != len(KIMI_EVENTS) + 1:
        return False
    for name, section in zip(KIMI_EVENTS, sections[1:]):
        if section.count(f'event = "{name}"') != 1:
            return False
        commands = [_kimi_command_value(line) for line in section.splitlines()]
        commands = [command for command in commands if command is not None]
        if len(commands) != 1 or not _kimi_command_is_ours(commands[0]):
            return False
    return True


def _kimi_hook_state():
    path = _kimi_config_path()
    try:
        text = _read_kimi_config(path)
        bounds = _kimi_managed_bounds(text)
    except (OSError, UnicodeError):
        return path, '存在但不可读'
    except ValueError:
        return path, '配置冲突'
    outside = text if bounds is None else text[:bounds[0]] + text[bounds[1]:]
    if _has_unmanaged_kimi_command(outside):
        return path, '存在未受管 Kimi 命令'
    if bounds is None:
        return path, '未接线'
    block = text[bounds[0]:bounds[1]]
    return path, '已接线' if _kimi_block_valid(block) else '受管块内容异常'


def _render_kimi_hooks() -> str:
    command = (f'{shlex.quote(sys.executable)} '
               f'{shlex.quote(str(Path(__file__).resolve()))} --agent Kimi')
    template = (_templates_dir() / 'kimi-code-hooks.toml').read_text()
    return template.replace('__COMMAND__', json.dumps(command, ensure_ascii=False))


def _write_kimi_config(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, tmp_name = tempfile.mkstemp(prefix=f'.{path.name}.project-handoff-',
                                            dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(text.encode('utf-8'))
            output.flush()
            os.fsync(output.fileno())
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def cmd_kimi_hooks(action: str) -> int:
    path, state = _kimi_hook_state()
    if action == 'status':
        print(f'Kimi Code CLI Hooks（{path}）：{state}')
        return 0
    if state in {'存在但不可读', '配置冲突', '存在未受管 Kimi 命令'}:
        print(f'Kimi Hooks {state}，未修改任何文件：{path}')
        return 2
    try:
        text = _read_kimi_config(path)
        bounds = _kimi_managed_bounds(text)
        if action == 'disable':
            if bounds is None:
                print(f'Kimi Hooks 未接线，无需修改：{path}')
                return 0
            updated = text[:bounds[0]] + text[bounds[1]:]
        else:
            block = _render_kimi_hooks()
            if bounds is None:
                separator = '' if not text or text.endswith(('\n', '\r')) else '\n'
                updated = text + separator + block
            else:
                updated = text[:bounds[0]] + block + text[bounds[1]:]
        _write_kimi_config(path, updated)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f'Kimi Hooks 写入失败（{type(exc).__name__}），未修改任何文件：{path}')
        return 2
    print(f'Kimi Hooks 已{"启用" if action == "enable" else "停用"}：{path}（仅修改受管块）')
    return 0


HOOK_CONFIGS = {'.codex/hooks.json': 'Codex', '.zcode/config.json': 'ZCode',
                '.claude/settings.json': 'ClaudeCode', '.claude/settings.local.json': 'ClaudeCode(本地)',
                '.qwen/settings.json': 'QwenWork', '.pi/extensions/project-handoff.ts': 'Pi'}

# ===== 项目级钩子接线生成（--hooks）：探测本机环境，按本机解释器与路径生成配置 =====
# 钩子配置是机器本地的：生成的命令带本机绝对路径，enable 同时把目标路径并进 .gitignore
# 受管块，保证配置永不入库、每台机器各自生成自己的。
WIRING_BEGIN = '# >>> project-handoff:hook-configs:v1 >>>'
WIRING_END = '# <<< project-handoff:hook-configs:v1 <<<'
# agent -> (家目录探测标记, 项目级目标, 事件集, 配置形态)；Pi 扩展单独渲染，Kimi/DSH 走用户级专属命令。
WIRING_TARGETS = {
    'Codex': ('.codex', '.codex/hooks.json',
              ('SessionStart', 'UserPromptSubmit', 'Stop', 'Interrupt', 'SessionEnd'), 'flat'),
    'ZCode': ('.zcode', '.zcode/config.json',
              ('SessionStart', 'UserPromptSubmit', 'Stop', 'SessionEnd'), 'zcode'),
    'QwenWork': ('.qwen', '.qwen/settings.json',
                 ('SessionStart', 'UserPromptSubmit', 'Stop'), 'flat'),
    'ClaudeCode': ('.claude', '.claude/settings.local.json',
                   ('SessionStart', 'UserPromptSubmit', 'Stop', 'SessionEnd'), 'flat'),
}
PI_TARGET = '.pi/extensions/project-handoff.ts'
WIRING_GITIGNORE = ('.codex/hooks.json', '.zcode/config.json', '.qwen/settings.json',
                    '.claude/settings.local.json', PI_TARGET)
WIRING_TRACK_SCAN = WIRING_GITIGNORE + ('.claude/settings.json',)  # 旧版接线遗留位


def _quote_argv(argv):
    """平台正确的命令行引用：Windows cmd 双引号，POSIX shlex 单引号。"""
    if os.name == 'nt':
        return ' '.join('"%s"' % a for a in argv)
    return ' '.join(shlex.quote(a) for a in argv)


def _hook_command(agent: str) -> str:
    """生成的钩子命令：解释器=运行本生成器的 Python（本机必然可用），脚本=当前脚本绝对路径。"""
    return _quote_argv([sys.executable, str(Path(__file__).resolve()), '--agent', agent])


def _load_json_config(path: Path):
    try:
        return json.loads(path.read_text()), None
    except (OSError, UnicodeError) as exc:
        return None, f'不可读（{type(exc).__name__}）'
    except ValueError:
        return None, '不是合法 JSON'


def _hooks_container(data, fmt: str):
    hooks = data.setdefault('hooks', {})
    return hooks.setdefault('events', {}) if fmt == 'zcode' else hooks


def _is_our_hook(hook) -> bool:
    return 'agent_hook.py' in str(hook.get('command', ''))


def _merge_json_wiring(path: Path, agent: str, events, fmt: str, command: str) -> str:
    """幂等合并：更新指向本系统脚本的命令、补缺失事件；其余条目一字不动。损坏即中止零写入。"""
    if path.exists():
        data, err = _load_json_config(path)
        if err:
            return f'中止：{path.name}{err}，未修改'
    else:
        data = {}
    container = _hooks_container(data, fmt)
    if fmt == 'zcode':
        data['hooks'].setdefault('enabled', True)  # 新生成时与模板一致；用户显式关闭则保留 false
    changed = False
    for event in events:
        entries = container.setdefault(event, [])
        ours = [h for entry in entries for h in entry.get('hooks', []) if _is_our_hook(h)]
        if ours:
            for hook in ours:
                if hook.get('command') != command:
                    hook['command'] = command
                    changed = True
            continue
        entries.append({'hooks': [{'type': 'command', 'command': command, 'timeout': 3}]})
        changed = True
    if not changed:
        return '已是最新接线'
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, data)
    return '已写入'


def _strip_json_wiring(path: Path, fmt: str) -> str:
    if not path.exists():
        return '无接线'
    data, err = _load_json_config(path)
    if err:
        return f'中止：{path.name}{err}，未修改'
    container = _hooks_container(data, fmt)
    changed = False
    for event in list(container):
        kept = []
        for entry in container[event]:
            hooks = [h for h in entry.get('hooks', []) if not _is_our_hook(h)]
            if len(hooks) != len(entry.get('hooks', [])):
                changed = True
            if hooks:
                entry['hooks'] = hooks
                kept.append(entry)
        if kept:
            container[event] = kept
        else:
            del container[event]
            changed = True
    if changed:
        atomic_json(path, data)
        return '已移除本系统条目'
    return '无接线'


def _merge_gitignore_block(root: Path) -> str:
    gitignore = root / '.gitignore'
    text = gitignore.read_text() if gitignore.is_file() else ''
    begins, ends = text.count(WIRING_BEGIN), text.count(WIRING_END)
    if begins != ends or begins > 1:
        return '中止：受管标记不完整或重复，未修改'
    block = WIRING_BEGIN + '\n' + '\n'.join(WIRING_GITIGNORE) + '\n' + WIRING_END
    if begins:
        start = text.index(WIRING_BEGIN)
        end = text.index(WIRING_END) + len(WIRING_END)
        if text[start:end] == block:
            return '受管块已是最新'
        gitignore.write_text(text[:start] + block + text[end:])
        return '受管块已规范化'
    separator = '' if not text or text.endswith(('\n', '\r')) else '\n'
    gitignore.write_text(text + separator + block + '\n')
    return '已合并受管块'


def _strip_gitignore_block(root: Path) -> str:
    gitignore = root / '.gitignore'
    if not gitignore.is_file():
        return '无受管块'
    text = gitignore.read_text()
    begins, ends = text.count(WIRING_BEGIN), text.count(WIRING_END)
    if begins != ends or begins > 1:
        return '中止：受管标记异常，未修改'
    if begins == 0:
        return '无受管块'
    start = text.index(WIRING_BEGIN)
    end = text.index(WIRING_END) + len(WIRING_END)
    tail = text[end:]
    if tail.startswith('\r\n'):
        tail = tail[2:]
    elif tail.startswith('\n'):
        tail = tail[1:]
    gitignore.write_text(text[:start] + tail)
    return '已移除受管块'


def _render_pi_extension() -> str:
    """渲染 pi 适配扩展：HOOK_SCRIPT 指向当前脚本绝对路径（TS 字符串字面量）。"""
    template_path = _templates_dir() / '.pi' / 'extensions' / 'project-handoff.ts'
    try:
        template = template_path.read_text()
    except OSError:
        return None
    return template.replace('"__HOOK_SCRIPT__"', json.dumps(str(Path(__file__).resolve())))


def _merge_pi(root: Path, detected: bool) -> str:
    target = root / PI_TARGET
    if not detected:
        if target.exists() and 'agent_hook.py' in target.read_text():
            return '已接线（本机未探测到 pi，未改动；如需迁移请手动处理）'
        return '未生成（本机未探测到 pi）'
    if target.exists():
        text = target.read_text()
        if 'agent_hook.py' not in text and '__HOOK_SCRIPT__' not in text:
            return '中止：同名扩展已存在且不属于本系统，未修改'
    rendered = _render_pi_extension()
    if rendered is None:
        return '中止：找不到 .pi 扩展模板（请用安装副本的脚本执行）'
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.read_text() == rendered:
        return '已是最新接线'
    target.write_text(rendered)
    return '已写入'


def _detected_clients() -> list:
    home = Path.home()
    return [agent for agent, (marker, _, _, _) in WIRING_TARGETS.items()
            if (home / marker).is_dir()]


def _git_tracked(root: Path, rel: str) -> bool:
    try:
        out = subprocess.run(['git', '-C', str(root), 'ls-files', '--error-unmatch', rel],
                             capture_output=True, text=True, timeout=5)
        return out.returncode == 0
    except Exception:
        return False


def cmd_hooks(action: str, root: Path) -> int:
    lock_mode = 'msvcrt' if 'msvcrt' in sys.modules else 'fcntl'
    if action == 'status':
        print('== 钩子接线 ==')
        print(f'生成环境：{sys.executable}；平台：{os.name}；锁：{lock_mode}')
        print(f'探测到客户端：{"、".join(_detected_clients()) or "（家目录未见已知客户端）"}')
        for agent, (marker, target, _, _) in WIRING_TARGETS.items():
            path = root / target
            installed = '在位' if (Path.home() / marker).is_dir() else '未安装'
            if not path.is_file():
                state = '未生成'
            else:
                try:
                    state = '已接线' if 'agent_hook.py' in path.read_text() else '存在但无本系统命令'
                except OSError:
                    state = '不可读'
            print(f'  - {agent}：客户端{installed}；{target} {state}')
        pi_path = root / PI_TARGET
        pi_state = '未生成'
        if pi_path.is_file():
            pi_state = '已接线' if 'agent_hook.py' in pi_path.read_text() else '存在但无本系统命令'
        print(f'  - Pi：客户端'
              f'{"在位" if (Path.home() / ".pi").is_dir() else "未安装"}；{PI_TARGET} {pi_state}')
        gitignore = root / '.gitignore'
        block = '受管块在位' if gitignore.is_file() and WIRING_BEGIN in gitignore.read_text() else '未合并'
        print(f'  - .gitignore：{block}')
        for rel in WIRING_TRACK_SCAN:
            if _git_tracked(root, rel):
                print(f'  [存量警告] {rel} 已被 git 跟踪：'
                      f'其他机器会拿到本机路径，请执行 git rm --cached "{rel}"')
        return 0
    if action == 'enable':
        detected = _detected_clients()
        failures = 0
        print(f'探测到客户端：{"、".join(detected) or "（无）"}')
        for agent in detected:
            _, target, events, fmt = WIRING_TARGETS[agent]
            result = _merge_json_wiring(root / target, agent, events, fmt, _hook_command(agent))
            if result.startswith('中止'):
                failures += 1
            print(f'  - {agent} → {target}：{result}')
        pi_result = _merge_pi(root, (Path.home() / '.pi').is_dir())
        if pi_result.startswith('中止'):
            failures += 1
        print(f'  - Pi → {PI_TARGET}：{pi_result}')
        print(f'  - .gitignore：{_merge_gitignore_block(root)}')
        for rel in WIRING_TRACK_SCAN:
            if _git_tracked(root, rel):
                print(f'  [存量警告] {rel} 已被 git 跟踪：'
                      f'其他机器会拿到本机路径，请执行 git rm --cached "{rel}"')
        if failures:
            print('存在中止项：对应文件未修改，请先处理再重跑。')
            return 2
        print('完成。验证：python3 <安装副本> --hooks status')
        return 0
    # disable：无论是否探测到客户端，凡存在的目标文件都清本系统条目
    for _, (marker, target, _, fmt) in WIRING_TARGETS.items():
        print(f'  - {target}：{_strip_json_wiring(root / target, fmt)}')
    print(f'  - {PI_TARGET}：{_strip_pi(root)}')
    print(f'  - .gitignore：{_strip_gitignore_block(root)}')
    return 0


def _strip_pi(root: Path) -> str:
    target = root / PI_TARGET
    if not target.is_file():
        return '无接线'
    try:
        text = target.read_text()
    except OSError:
        return '不可读，未修改'
    if 'agent_hook.py' not in text:
        return '无接线'
    template_path = _templates_dir() / '.pi' / 'extensions' / 'project-handoff.ts'
    try:
        if text == template_path.read_text().replace('"__HOOK_SCRIPT__"',
                                                     json.dumps(str(Path(__file__).resolve()))):
            target.unlink()
            return '已移除（本系统生成的扩展文件）'
    except OSError:
        pass
    return '内容与当前生成物不一致，未删除（请人工确认后手动处理）'

# 这些 JSON 配置常先于本系统存在（permissions、模型等）；存在但无本系统命令时按未接线报告。
JSON_HOOK_CONFIGS = {'.codex/hooks.json', '.zcode/config.json', '.claude/settings.json',
                     '.claude/settings.local.json'}


def _parses_as_json_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


def _hook_chain(root: Path):
    """项目内各家钩子配置的接线状态：(agent, 相对路径, 状态)。"""
    chain = []
    for rel, agent in HOOK_CONFIGS.items():
        path = root / rel
        if not path.is_file():
            chain.append((agent, rel, '未接线'))
            continue
        try:
            text = path.read_text()
        except OSError:
            chain.append((agent, rel, '存在但不可读'))
            continue
        if 'agent_hook.py' in text:
            chain.append((agent, rel, '存在且命令指向本系统脚本'))
        elif rel in JSON_HOOK_CONFIGS and _parses_as_json_object(text):
            chain.append((agent, rel, '未接线（文件已有其他配置，未改动）'))
        else:
            chain.append((agent, rel, '存在但未指向本系统脚本'))
    return chain


def cmd_status(root: Path) -> int:
    settings, err = load_config(root / '.agent-handoff.json')
    print('== project-handoff 状态 ==')
    if settings is None:
        print(f'模式：配置无效（{err}）')
    else:
        print(f"模式：{'开启' if settings.get('enabled') else '关闭'}"
              f"（schema v{settings.get('version')}）")
    print('入口链：')
    for agent, rel, state in _hook_chain(root):
        print(f'  - {agent}（{rel}）：{state}')
    kimi_path, kimi_state = _kimi_hook_state()
    print(f'  - Kimi Code CLI（{kimi_path}）：{kimi_state}')
    print('文件所有权（以下属于本系统）：.agent-handoff.json、AGENTS.md「多 Agent 交接」段、'
          'HANDOVER.md、docs/execution/（运行记录与归档）')
    runs_dir = root / 'docs' / 'execution' / 'agent-runs'
    print('最近运行：')
    recent = []
    if runs_dir.is_dir():
        recent = sorted(((d, _run_state(d)) for d in runs_dir.iterdir()
                         if d.is_dir() and d.name != 'archive'),
                        key=lambda t: t[1].get('updated_at', ''), reverse=True)[:3]
    if recent:
        for d, state in recent:
            print(f"  - {state.get('agent', '?')} {state.get('started_at', '?')} "
                  f"last={state.get('last_event', '?')}（{d.name}）")
    else:
        print('  （暂无运行记录）')
    exec_dir = root / 'docs' / 'execution'
    handover = root / 'HANDOVER.md'
    print(f'占用：docs/execution {_dir_size(exec_dir)} 字节、run {_count_runs(runs_dir)} 个；'
          f'HANDOVER {handover.stat().st_size if handover.is_file() else 0} 字节')
    print(f'如何关闭：python3 {Path(__file__).resolve()} --disable（保留全部记录）；'
          f'彻底卸载：删 .agent-handoff.json 与 docs/execution/，删 AGENTS.md 交接段')
    return 0


def cmd_doctor(root: Path) -> int:
    failures, warns = [], []

    def check(ok, label, detail=''):
        print(f"{'[PASS]' if ok else '[FAIL]'} {label}{': ' + detail if detail else ''}")
        if not ok:
            failures.append(label)

    def warn(label, detail=''):
        print(f'[WARN] {label}{": " + detail if detail else ""}')
        warns.append(label)

    check(sys.version_info >= (3, 9), 'Python >= 3.9', sys.version.split()[0])
    settings, err = load_config(root / '.agent-handoff.json')
    check(settings is not None, '配置可解析',
          err or f"v{settings.get('version')} enabled={settings.get('enabled')}")
    now = datetime.now().astimezone()
    check(now.utcoffset() is not None, '本地时区生效', str(now.tzinfo))
    exec_dir = root / 'docs' / 'execution'
    try:
        exec_dir.mkdir(parents=True, exist_ok=True)
        probe = exec_dir / '.doctor-probe'
        probe.write_text('')
        probe.unlink()
        check(True, 'docs/execution 可写')
    except OSError as exc:
        check(False, 'docs/execution 可写', type(exc).__name__)
    for agent, rel, state in _hook_chain(root):
        if state.startswith('未接线'):
            warn('入口链', f'{agent}（{rel}）{state}——文件交接仍可用（L0/L1）')
        elif '未指向' in state or '不可读' in state:
            warn('入口链', f'{agent}（{rel}）{state}')
    kimi_path, kimi_state = _kimi_hook_state()
    if kimi_state != '已接线':
        warn('入口链', f'Kimi Code CLI（{kimi_path}）{kimi_state}——文件交接仍可用（L0/L1）')
    agents_md = root / 'AGENTS.md'
    check(agents_md.is_file() and AGENTS_SECTION_MARKER in agents_md.read_text(),
          'AGENTS.md 交接段在位')
    if (root / 'HANDOVER.md').is_file():
        print('[PASS] HANDOVER.md 在位')
    else:
        warn('HANDOVER.md 不存在', '关闭状态或从未启用时正常；启用后建议存在')
    print(f'结论：{"发现 FAIL" if failures else "无 FAIL"}（{len(warns)} 条 WARN）。'
          f'详情：python3 {Path(__file__).resolve()} --status')
    return 1 if failures else 0


def cmd_gc(root: Path, keep_per_agent: int = 20, min_per_agent: int = 2,
           index_max_lines: int = 200, handover_max_bytes: int = HANDOVER_GC_MAX_BYTES,
           handover_max_lines: int = HANDOVER_GC_MAX_LINES, keep_sections: int = 3) -> int:
    exec_dir = root / 'docs' / 'execution'
    runs_dir = exec_dir / 'agent-runs'
    before_bytes, before_runs = _dir_size(exec_dir), _count_runs(runs_dir)
    recovered = recover_orphans(runs_dir, datetime.now().astimezone())
    head = _git_head(root)
    archived = _rotate_runs(runs_dir, keep_per_agent, min_per_agent, index_max_lines, head)
    compacted = _compact_handover(root, handover_max_bytes, handover_max_lines, keep_sections)
    handover = root / 'HANDOVER.md'
    print(f'--gc 完成：回收孤儿 {len(recovered)} 个；归档 run {archived} 个'
          f'（每 agent 保留 {keep_per_agent}，至少 {min_per_agent}）；'
          f'HANDOVER {"已瘦身（归档 " + compacted + "）" if compacted else "未变"}。')
    print(f'占用：docs/execution {before_bytes} → {_dir_size(exec_dir)} 字节；'
          f'run {before_runs} → {_count_runs(runs_dir)} 个；'
          f'HANDOVER {handover.stat().st_size if handover.is_file() else 0} 字节。')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--agent', default=None,
                        choices=['Codex', 'ZCode', 'ClaudeCode', 'QwenWork', 'Pi', 'Kimi', 'DSH'])
    parser.add_argument('--enable', action='store_true')
    parser.add_argument('--disable', action='store_true')
    parser.add_argument('--gc', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--doctor', action='store_true')
    parser.add_argument('--kimi-hooks', choices=['enable', 'status', 'disable'])
    parser.add_argument('--hooks', choices=['status', 'enable', 'disable'])
    args = parser.parse_args()
    if args.kimi_hooks:
        return cmd_kimi_hooks(args.kimi_hooks)
    if args.hooks:
        root = resolve_project_root(Path.cwd(), Path.home())
        if root is None:
            print('未找到项目根（向上未命中 .agent-handoff.json 或 .git），未做任何修改。')
            return 2
        return cmd_hooks(args.hooks, root)
    if args.enable or args.disable or args.gc or args.status or args.doctor:
        root = resolve_project_root(Path.cwd(), Path.home())
        if root is None:
            print('未找到项目根（向上未命中 .agent-handoff.json 或 .git），未做任何修改。')
            return 2
        if args.enable:
            return cmd_enable(root)
        if args.disable:
            return cmd_disable(root)
        if args.status:
            return cmd_status(root)
        if args.doctor:
            return cmd_doctor(root)
        return cmd_gc(root)
    if not args.agent:
        parser.error('事件模式需要 --agent；命令模式见 --enable / --disable')
    event = json.load(sys.stdin)
    if not isinstance(event, dict) or not isinstance(event.get('cwd'), str):
        return
    cwd = Path(event['cwd']).resolve()
    ROOT = resolve_project_root(cwd, Path.home())
    if ROOT is None:
        return
    settings, config_error = load_config(ROOT / '.agent-handoff.json')
    if settings is None or settings.get('enabled') is not True:
        return
    name = event.get('hook_event_name')
    session = event.get('session_id')
    if name not in EVENTS or not isinstance(session, str) or not session:
        return
    now_dt = datetime.now().astimezone()
    now = now_dt.isoformat(timespec='seconds')
    key = hashlib.sha256(session.encode()).hexdigest()[:20]
    runs_dir = ROOT / 'docs/execution/agent-runs'
    if name == 'SessionStart':
        recover_orphans(runs_dir, now_dt)
    folder = runs_dir / f'{args.agent}-{key}'
    folder.mkdir(parents=True, exist_ok=True)
    # Per-session lock protects concurrent events; human notes are created once only.
    pid = event.get('pid')
    with (folder / '.lock').open('a') as lock:
        _lock_exclusive(lock)
        lock.truncate(0)
        lock.write(heartbeat_payload(pid, now_dt))
        runtime = folder / 'runtime.json'
        state = json.loads(runtime.read_text()) if runtime.exists() else {}
        state.update(agent=args.agent, session_id=session, updated_at=now,
                     last_event=name, business_status='待 Agent 核对，钩子不判断业务完成')
        state.setdefault('started_at', now)
        state.setdefault('run_id', f'{args.agent}-{key}')
        statuses = {'SessionStart': '会话已启动／恢复', 'UserPromptSubmit': '进行中',
                    'Stop': '回合结束，业务完成情况待核对',
                    'Interrupt': '已中断，待接手', 'SessionEnd': '会话已关闭，业务完成情况待核对'}
        state['runtime_status'] = statuses[name]
        turn_id = event.get('turn_id')
        if isinstance(turn_id, str):
            state['turn_id'] = turn_id
        atomic_json(runtime, state)
        # Whitelist metadata: never save prompt, response, commands or transcript contents.
        record = {k: state[k] for k in ['run_id', 'agent', 'updated_at', 'last_event', 'runtime_status']}
        with (folder / 'events.jsonl').open('a') as output:
            output.write(json.dumps(record, ensure_ascii=False) + '\n')
        handover = folder / 'handover.md'
        if not handover.exists():
            with handover.open('x') as note:
                note.write(f'''# Agent 交接记录

- 运行编号：{args.agent}-{key}（自动生成；业务任务沿用原编号）
- 负责 Agent：{args.agent}
- 创建时间：{now}（本地时间）
- 业务任务编号：待填写
- 目标与范围：待填写
- 对应任务文档／台账：待填写
- 业务状态：待核对
- 已完成与核验：待填写
- 产物与证据：待填写
- 未完成与阻塞：待填写
- 下一步：待填写
- 授权范围：按最新用户明确指令，不因钩子扩大授权

自动运行状态见 runtime.json；本文件由 Agent 补齐，钩子不会覆盖已有内容。
已有任务台账时填写入口和简短交接，不重复复制完整过程。
''')
    if name in {'SessionStart', 'UserPromptSubmit'}:
        context = (f'本项目自动运行记录已建立：{folder.relative_to(ROOT)}。'
                   '先读 AGENTS.md、HANDOVER.md 及对应任务台账；沿用业务任务编号。'
                   f'结束前更新对应任务记录和 {handover.relative_to(ROOT)} 的简短摘要／入口，'
                   '并同步 HANDOVER.md，最终回复附记录路径；自动运行状态不等于任务完成。')
        root_handover = ROOT / 'HANDOVER.md'
        if root_handover.is_file():
            root_text = root_handover.read_text()
            if (len(root_text.encode()) > HANDOVER_GC_MAX_BYTES
                    or len(root_text.splitlines()) > HANDOVER_GC_MAX_LINES):
                script = Path(sys.argv[0]).resolve() if sys.argv[0] else 'agent_hook.py'
                context += (f' HANDOVER.md 超过瘦身阈值（8KB/300 行）：'
                            f'征得用户同意后可运行 `{script} --gc` 瘦身归档。')
        if args.agent == 'Kimi':
            print(context if name == 'UserPromptSubmit' else '{}')
        else:
            print(json.dumps({'hookSpecificOutput': {'hookEventName': name, 'additionalContext': context}}, ensure_ascii=False))
    elif name == 'Stop' and '待填写' in handover.read_text():
        if args.agent == 'Kimi':
            print(f'运行状态已保存；交接记录尚有待填写项：{handover.relative_to(ROOT)}。请补齐任务摘要或已有台账入口；本提示不代表业务验收。')
        else:
            print(json.dumps({'systemMessage': f'运行状态已保存；交接记录尚有待填写项：{handover.relative_to(ROOT)}。请补齐任务摘要或已有台账入口；本提示不代表业务验收。'}, ensure_ascii=False))
    else:
        print('{}')


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        # A journal failure must never block unrelated work or reveal input data.
        print(f'Project handoff hook: recording failed ({type(exc).__name__}); task may continue.', file=sys.stderr)
        print('{}')
