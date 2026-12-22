"""--hooks 项目级接线：按本机环境生成、幂等合并、gitignore 受管块、存量警告。"""
import json
import subprocess

from conftest import make_project, run_cmd

MARKERS = {'Codex': '.codex', 'ZCode': '.zcode', 'QwenWork': '.qwen', 'ClaudeCode': '.claude'}


def make_homes(tmp_path, clients):
    home = tmp_path / 'home'
    for client in clients:
        (home / MARKERS[client]).mkdir(parents=True, exist_ok=True)
    return home


def wire_events(path, fmt='flat'):
    data = json.loads(path.read_text())
    container = data['hooks']['events'] if fmt == 'zcode' else data['hooks']
    return sorted(container)


def test_enable_generates_for_detected_clients_only(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, ['Codex', 'ZCode', 'ClaudeCode'])
    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 0, r.stdout + r.stderr

    codex = json.loads((p / '.codex' / 'hooks.json').read_text())
    assert wire_events(p / '.codex' / 'hooks.json') == sorted(
        ['SessionStart', 'UserPromptSubmit', 'Stop', 'Interrupt', 'SessionEnd'])
    codex_cmd = codex['hooks']['SessionStart'][0]['hooks'][0]['command']
    assert 'agent_hook.py' in codex_cmd and 'Codex' in codex_cmd

    zcode = json.loads((p / '.zcode' / 'config.json').read_text())
    assert wire_events(p / '.zcode' / 'config.json', fmt='zcode') == sorted(
        ['SessionStart', 'UserPromptSubmit', 'Stop', 'SessionEnd'])
    zcode_cmd = zcode['hooks']['events']['SessionStart'][0]['hooks'][0]['command']
    assert 'agent_hook.py' in zcode_cmd and 'ZCode' in zcode_cmd

    claude = p / '.claude' / 'settings.local.json'
    assert claude.is_file()
    claude_cmd = json.loads(claude.read_text())['hooks']['Stop'][0]['hooks'][0]['command']
    assert 'agent_hook.py' in claude_cmd and 'ClaudeCode' in claude_cmd
    assert not (p / '.claude' / 'settings.json').exists()

    assert not (p / '.qwen' / 'settings.json').exists()
    assert not (p / '.pi' / 'extensions' / 'project-handoff.ts').exists()

    gitignore = (p / '.gitignore').read_text()
    assert 'project-handoff:hook-configs:v1' in gitignore
    assert '.claude/settings.local.json' in gitignore and '.codex/hooks.json' in gitignore


def test_enable_is_idempotent(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, ['ClaudeCode'])
    assert run_cmd(p, '--hooks', 'enable', home=home).returncode == 0
    before = {f: f.read_bytes() for f in p.rglob('*') if f.is_file()}
    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 0
    after = {f: f.read_bytes() for f in p.rglob('*') if f.is_file()}
    assert before == after


def test_enable_preserves_user_hooks_and_keys(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, ['ClaudeCode'])
    local = p / '.claude' / 'settings.local.json'
    local.parent.mkdir(parents=True)
    local.write_text(json.dumps({
        'permissions': {'allow': ['Bash']},
        'hooks': {'SessionStart': [{'hooks': [
            {'type': 'command', 'command': 'my-own-hook --flag'}]}]},
    }), encoding='utf-8')

    assert run_cmd(p, '--hooks', 'enable', home=home).returncode == 0
    data = json.loads(local.read_text())
    assert data['permissions'] == {'allow': ['Bash']}
    entries = data['hooks']['SessionStart']
    commands = [h['command'] for entry in entries for h in entry['hooks']]
    assert 'my-own-hook --flag' in commands
    assert any('agent_hook.py' in c for c in commands)
    assert 'Stop' in data['hooks']


def test_corrupt_target_aborts_without_writing(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, ['Codex'])
    bad = p / '.codex' / 'hooks.json'
    bad.parent.mkdir(parents=True)
    bad.write_text('{ broken json', encoding='utf-8')
    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 2
    assert '中止' in r.stdout
    assert bad.read_text() == '{ broken json'


def test_disable_removes_ours_keeps_user_hooks(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, ['ClaudeCode'])
    local = p / '.claude' / 'settings.local.json'
    local.parent.mkdir(parents=True)
    local.write_text(json.dumps({
        'hooks': {'SessionStart': [{'hooks': [
            {'type': 'command', 'command': 'my-own-hook'}]}]},
    }), encoding='utf-8')

    assert run_cmd(p, '--hooks', 'enable', home=home).returncode == 0
    assert run_cmd(p, '--hooks', 'disable', home=home).returncode == 0
    data = json.loads(local.read_text())
    commands = [h['command'] for entry in data['hooks']['SessionStart'] for h in entry['hooks']]
    assert commands == ['my-own-hook']
    assert 'Stop' not in data['hooks']
    gitignore = (p / '.gitignore').read_text()
    assert 'project-handoff:hook-configs:v1' not in gitignore


def test_pi_extension_rendered_and_conflict_aborts(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, [])
    (home / '.pi').mkdir(parents=True, exist_ok=True)
    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 0
    ext = p / '.pi' / 'extensions' / 'project-handoff.ts'
    assert ext.is_file()
    assert '__HOOK_SCRIPT__' not in ext.read_text()
    assert 'agent_hook.py' in ext.read_text()

    ext.write_text('export default function () {} // my own extension', encoding='utf-8')
    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 2 and '中止' in r.stdout
    assert ext.read_text().startswith('export default')


def test_tracked_hook_config_warns_with_rm_cached_hint(tmp_path):
    p = make_project(tmp_path, config=None, git=False)
    subprocess.run(['git', 'init', '-q', str(p)], check=True)
    home = make_homes(tmp_path, ['ClaudeCode'])
    local = p / '.claude' / 'settings.local.json'
    local.parent.mkdir(parents=True)
    local.write_text('{}', encoding='utf-8')
    # 模拟存量入库：全局 gitignore 可能排除 .claude/settings.local.json，用 -f 强制进索引
    subprocess.run(['git', '-C', str(p), 'add', '-f', '.claude/settings.local.json'], check=True)

    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 0
    assert '存量警告' in r.stdout
    assert 'git rm --cached ".claude/settings.local.json"' in r.stdout


def test_no_detected_client_still_protects_gitignore(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, [])
    r = run_cmd(p, '--hooks', 'enable', home=home)
    assert r.returncode == 0
    assert '（无）' in r.stdout
    assert not (p / '.claude' / 'settings.local.json').exists()
    assert 'project-handoff:hook-configs:v1' in (p / '.gitignore').read_text()


def test_status_reports_environment_and_matrix(tmp_path):
    p = make_project(tmp_path, config=None)
    home = make_homes(tmp_path, ['ClaudeCode'])
    assert run_cmd(p, '--hooks', 'enable', home=home).returncode == 0
    r = run_cmd(p, '--hooks', 'status', home=home)
    assert r.returncode == 0
    for needle in ('生成环境', '锁：', '探测到客户端', '.claude/settings.local.json 已接线', '受管块在位'):
        assert needle in r.stdout, needle
