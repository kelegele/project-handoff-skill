"""Claude Code wiring: template, event contract, and honest status reporting."""
import hashlib
import importlib.util
import json

from conftest import REPO_ROOT, SCRIPT, make_project, run_cmd, run_hook

spec = importlib.util.spec_from_file_location('agent_hook', SCRIPT)
agent_hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent_hook)

TEMPLATE = REPO_ROOT / 'project-handoff' / 'assets' / 'templates' / '.claude' / 'settings.json'
# Claude Code 没有 Interrupt 事件：模板只接四类，中断 run 由心跳超时回收。
CLAUDE_EVENTS = ['SessionStart', 'UserPromptSubmit', 'Stop', 'SessionEnd']


def claude_event(name, sid, project):
    """真实 Claude Code 负载：无 prompt 字段，带 transcript_path；两者都不得落盘。"""
    return {'hook_event_name': name, 'session_id': sid,
            'transcript_path': '/home/user/.claude/projects/SECRET-TRANSCRIPT.jsonl',
            'cwd': str(project)}


def test_template_wires_four_claude_events():
    data = json.loads(TEMPLATE.read_text())
    assert sorted(data['hooks']) == sorted(CLAUDE_EVENTS)
    for name in CLAUDE_EVENTS:
        entries = data['hooks'][name]
        assert len(entries) == 1
        hook = entries[0]['hooks'][0]
        assert hook['command'] == '__COMMAND__'
        assert hook['type'] == 'command'
        assert 'timeout' in hook


def test_hook_config_registry_includes_claude():
    assert agent_hook.HOOK_CONFIGS['.claude/settings.json'] == 'ClaudeCode'
    assert '.claude/settings.json' in agent_hook.JSON_HOOK_CONFIGS


def test_claude_style_events_record_metadata_only(tmp_path):
    p = make_project(tmp_path)
    for name in CLAUDE_EVENTS:
        r = run_hook(p, agent='ClaudeCode', event=claude_event(name, 'cl1', p))
        assert r.returncode == 0, r.stderr
    key = hashlib.sha256('cl1'.encode()).hexdigest()[:20]
    run = p / 'docs' / 'execution' / 'agent-runs' / f'ClaudeCode-{key}'
    runtime = json.loads((run / 'runtime.json').read_text())
    assert runtime['agent'] == 'ClaudeCode'
    assert runtime['last_event'] == 'SessionEnd'
    lines = (run / 'events.jsonl').read_text().strip().splitlines()
    assert len(lines) == len(CLAUDE_EVENTS)
    for f in p.rglob('*'):
        if f.is_file():
            assert 'SECRET-TRANSCRIPT' not in f.read_text(), f


def test_claude_session_context_and_stop_nudge(tmp_path):
    p = make_project(tmp_path)
    r = run_hook(p, agent='ClaudeCode', event=claude_event('SessionStart', 'cl2', p))
    out = json.loads(r.stdout)
    assert out['hookSpecificOutput']['hookEventName'] == 'SessionStart'
    assert 'additionalContext' in out['hookSpecificOutput']
    stop = run_hook(p, agent='ClaudeCode', event=claude_event('Stop', 'cl2', p))
    assert 'systemMessage' in json.loads(stop.stdout)


def test_unrelated_claude_settings_reported_as_unwired(tmp_path):
    p = make_project(tmp_path)
    claude_dir = p / '.claude'
    claude_dir.mkdir()
    (claude_dir / 'settings.json').write_text('{"permissions": {"allow": ["Bash"]}}')
    states = {rel: state for _, rel, state in agent_hook._hook_chain(p)}
    assert states['.claude/settings.json'] == '未接线（文件已有其他配置，未改动）'
    # 接线后应报告指向本系统脚本
    hook = dict(type='command', command='python3 scripts/agent_hook.py --agent ClaudeCode')
    settings = {'permissions': {'allow': ['Bash']},
                'hooks': {'SessionStart': [{'hooks': [hook]}]}}
    (claude_dir / 'settings.json').write_text(json.dumps(settings, ensure_ascii=False))
    states = {rel: state for _, rel, state in agent_hook._hook_chain(p)}
    assert states['.claude/settings.json'] == '存在且命令指向本系统脚本'


def test_doctor_warns_not_fails_on_unrelated_claude_settings(tmp_path):
    p = make_project(tmp_path)
    assert run_cmd(p, '--enable', home=tmp_path / 'home').returncode == 0
    (p / '.claude').mkdir()
    (p / '.claude' / 'settings.json').write_text('{"permissions": {"allow": ["Bash"]}}')
    r = run_cmd(p, '--doctor', home=tmp_path / 'home')
    assert r.returncode == 0, r.stderr
    assert 'ClaudeCode' in r.stdout and '未接线' in r.stdout
    assert '[FAIL]' not in r.stdout
