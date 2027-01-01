# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic launcher contracts. Never open a browser or an owner's profile."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / 'shared/lt_chrome/lt-chrome.cjs'
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='Node unavailable')
KEYS = ('adapter', 'chromium', 'chromium_user_data_dir', 'devtools_url', 'devtools_socket')


@pytest.fixture
def sandbox(tmp_path):
    # Every discovery root is temporary; subprocesses inherit no real config locations.
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LT_SUITE_', 'XDG_', 'CHROME_'))
           and k not in ('APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'PLUGIN_DATA')}
    env.update(HOME=str(tmp_path), USERPROFILE=str(tmp_path),
               APPDATA=str(tmp_path / 'roaming'), LOCALAPPDATA=str(tmp_path / 'local'),
               XDG_CONFIG_HOME=str(tmp_path / 'config'), XDG_CACHE_HOME=str(tmp_path / 'cache'))
    return tmp_path, env


def invoke(sandbox, *args, text=None):
    home, env = sandbox
    return subprocess.run([NODE, str(LAUNCHER), *args], encoding='utf-8', cwd=home, env=env,
                          input=text, capture_output=True, text=True, timeout=15)


def plan(sandbox, browser=None, *args, raw=None):
    home, env = sandbox
    if browser is not None or raw is not None:
        f = home / 'chosen.toml'
        text = raw if raw is not None else '[browser]\n' + ''.join(
            f'{k} = {json.dumps(v, ensure_ascii=False)}\n' for k, v in browser.items())
        f.write_bytes(text.encode('utf-8'))
        env['LT_SUITE_CONFIG'] = str(f)
    result = invoke(sandbox, '--plan', *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_builtin_defaults_match_defaults_toml(sandbox):
    p = plan(sandbox)
    defaults = tomllib.loads((ROOT / 'shared/config.defaults.toml').read_text(encoding='utf-8'))['browser']
    assert p['browser'] == {k: defaults[k] for k in KEYS}


def test_launcher_utf8_config_and_pipe_under_cp1252(sandbox, monkeypatch):
    # Node emits UTF-8 JSON even when Python's default pipe decoder is cp1252.
    monkeypatch.setattr(subprocess, '_text_encoding', lambda: 'cp1252')
    folder = 'caf\u00e9-\u6f22\u5b57'
    p = plan(sandbox, {'chromium_user_data_dir': folder})
    assert p['browser']['chromium_user_data_dir'] == folder
    assert p['profile_dir'] == str(sandbox[0] / folder)


def test_plan_preserves_bom_crlf_config_bytes(sandbox, monkeypatch):
    # Emulate Windows newline translation on Linux, including the double CR bug.
    original = Path.open
    def windows_open(self, mode='r', buffering=-1, encoding=None, errors=None, newline=None):
        if 'b' not in mode and 'w' in mode and newline is None:
            newline = '\r\n'
        return original(self, mode, buffering, encoding, errors, newline)
    monkeypatch.setattr(Path, 'open', windows_open)
    raw = '\ufeff[browser]\r\nadapter="auto"\r\n'
    p = plan(sandbox, raw=raw)
    assert p['action'] == 'start', p['reason']
    assert (sandbox[0] / 'chosen.toml').read_bytes() == raw.encode('utf-8')


@pytest.mark.parametrize('adapter', ['auto', 'chrome-devtools-mcp', 'antigravity'])
def test_start_adapters_serve_tools(sandbox, adapter):
    assert plan(sandbox, {'adapter': adapter})['action'] == 'start'


def test_allowed_url_patterns_stay_unwired(sandbox):
    assert plan(sandbox, raw='[lt]\nallowed_url_patterns=["https://example.lt.app/*"]\n') == plan(sandbox, raw='')


@pytest.mark.parametrize('adapter', ['claude-in-chrome', 'playwright-mcp', 'manual-paste'])
def test_quiet_adapters_serve_zero_tools(sandbox, adapter):
    plan(sandbox, {'adapter': adapter})
    sandbox[1]['PATH'] = ''
    hook = sandbox[0] / 'quiet-hook.cjs'
    hook.write_text("require('child_process').spawn=function(){throw Error('quiet adapter spawned a child')}", encoding='utf-8', newline="\n")
    sandbox[1]['NODE_OPTIONS'] = '--require=' + str(hook)
    messages = [dict(jsonrpc='2.0', id=1, method='initialize', params={'protocolVersion': '2025-03-26'}),
                dict(jsonrpc='2.0', method='notifications/initialized'),
                dict(jsonrpc='2.0', id=2, method='tools/list')]
    result = invoke(sandbox, text=''.join(json.dumps(m) + '\n' for m in messages))
    assert result.returncode == 0, result.stderr
    replies = [json.loads(s) for s in result.stdout.splitlines()]
    assert len(replies) == 2
    assert replies[1]['result'] == {'tools': []}
    assert 'instructions' not in replies[0]['result']
    assert result.stderr == ''


def test_zero_tool_server_protocol(sandbox):
    plan(sandbox, {'adapter': 'manual-paste'})
    versions = ['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25', '2099-01-01']
    requests = [dict(jsonrpc='2.0', id=i, method='initialize', params={'protocolVersion': v})
                for i, v in enumerate(versions)]
    requests += [dict(jsonrpc='2.0', id=5, method='ping'), dict(jsonrpc='2.0', id=6, method='unknown'),
                 dict(jsonrpc='2.0', method='unknown')]
    r = invoke(sandbox, text=''.join(json.dumps(x)+'\n' for x in requests))
    replies = [json.loads(s) for s in r.stdout.splitlines()]
    assert len(replies) == 7
    assert [x['result']['protocolVersion'] for x in replies[:5]] == versions[:4] + ['2025-11-25']
    assert replies[5]['result'] == {}
    assert replies[6]['error']['code'] == -32601


def test_workspace_cannot_start_when_platform_quiet(sandbox):
    home, env = sandbox
    cfg = Path(env['XDG_CONFIG_HOME']) / 'lt-suite/config.toml'
    if sys.platform == 'darwin':
        cfg = home / 'Library/Application Support/lt-suite/config.toml'
    elif sys.platform == 'win32':
        cfg = Path(env['APPDATA']) / 'lt-suite/config.toml'
    cfg.parent.mkdir(parents=True)
    cfg.write_text('[browser]\nadapter="claude-in-chrome"\n', encoding='utf-8', newline="\n")
    (home / 'lt-suite.toml').write_text('[browser]\nadapter="auto"\n', encoding='utf-8', newline="\n")
    p = plan(sandbox)
    assert p['action'] == 'serve-none'
    assert 'platform config chose' in p['reason']
    assert plan(sandbox, {'adapter': 'auto'})['action'] == 'start'
    cfg.write_text('[browser]\nadapter="auto"\n', encoding='utf-8', newline="\n")
    env.pop('LT_SUITE_CONFIG')
    (home / 'lt-suite.toml').write_text('[browser]\nadapter="manual-paste"\n', encoding='utf-8', newline="\n")
    assert plan(sandbox)['action'] == 'serve-none'


@pytest.mark.parametrize('url', ['http://127.0.0.1:9222', 'http://[::1]:9222/', 'http://127.0.0.1:80'])
def test_loopback_urls_accepted(sandbox, url):
    p = plan(sandbox, {'devtools_url': url, 'chromium': 'chrome-beta', 'chromium_user_data_dir': 'unused'})
    assert p['route'] == 'browser-url' and p['profile_dir'] == ''
    import hashlib
    assert p['devtools_url_sha256'] == hashlib.sha256(url.encode('utf-8')).hexdigest()


BAD_URLS = ['http://localhost:9222', 'http://0.0.0.0:9222', 'http://127.0.0.2:9222',
            'http://192.168.1.5:9222', 'http://2130706433:9222', 'http://127.0.0.1.nip.io:9222',
            'http://user:pw@127.0.0.1:9222', 'http://127.0.0.1:9222@evil.example',
            'https://127.0.0.1:9222', 'ws://127.0.0.1:9222', 'wss://127.0.0.1:9222',
            'http://127.0.0.1:0', 'http://127.0.0.1:70000', 'http://127.0.0.1:9222\n',
            'http://127.0.\t0.1:9222']


def config_core():
    sys.path.insert(0, str(ROOT / 'shared'))
    from ltcore import config
    return config


@pytest.mark.parametrize('url', BAD_URLS)
def test_non_loopback_urls_refused(sandbox, url):
    p = plan(sandbox, {'devtools_url': url})
    assert p['action'] == 'refuse'
    assert 'browser.devtools_url' in p['reason']
    core = config_core()
    doc = core.defaults()[0]
    doc['browser']['devtools_url'] = url
    errors, _ = core.check(doc)
    assert any('browser.devtools_url' in e for e in errors)


@pytest.mark.parametrize('char', ['"', '%', '!', '\n', '\x00'])
def test_user_data_dir_characters_refused(sandbox, char):
    p = plan(sandbox, {'chromium_user_data_dir': 'folder' + char})
    assert p['action'] == 'refuse'
    core = config_core()
    doc = core.defaults()[0]
    doc['browser']['chromium_user_data_dir'] = 'folder' + char
    assert any('browser.chromium_user_data_dir' in e for e in core.check(doc)[0])


def test_other_without_folder_refuses(sandbox):
    p = plan(sandbox, {'chromium': 'other'})
    assert p['action'] == 'refuse'
    assert 'browser.chromium_user_data_dir' in p['reason']


def test_user_data_dir_overrides_and_resolves(sandbox):
    home, _ = sandbox
    for folder, expected in [('relative', home / 'relative'), ('~/profile', home / 'profile')]:
        p = plan(sandbox, {'chromium': 'chrome-canary', 'chromium_user_data_dir': folder})
        assert p['profile_dir'] == str(expected)


def test_option_like_folder_stays_a_folder(sandbox):
    p = plan(sandbox, {'chromium_user_data_dir': '--isolated x'})
    assert p['profile_dir'] == str(sandbox[0] / '--isolated x')


@pytest.mark.parametrize('version,start', [('19.9.0',False), ('20.18.0',False), ('22.11.0',False),
    ('20.19.0',True), ('21.7.3',True), ('22.12.0',True), ('23.0.0',True), ('26.12.1',True)])
def test_node_gate(sandbox, version, start):
    assert (plan(sandbox, None, '--node-version', version)['action'] == 'start') == start


def test_secret_values_never_echoed(sandbox):
    p = plan(sandbox, {'devtools_url': 'http://u:synthetic-password@10.0.0.1:9222'})
    r = invoke(sandbox, text='{"jsonrpc":"2.0","id":1,"method":"initialize"}\n')
    output = json.dumps(p) + r.stdout + r.stderr
    output += ''.join(f.read_text(encoding='utf-8') for f in sandbox[0].rglob('last-start-*.json'))
    core = config_core()
    doc = core.defaults()[0]
    doc['browser']['devtools_url'] = 'http://u:synthetic-password@10.0.0.1:9222'
    output += str(core.check(doc))
    assert 'synthetic-password' not in output and '10.0.0.1' not in output
    assert 'value hidden' in str(core.check(doc))


def test_placeholder_values_ignored(sandbox):
    for value in ('$LT_SUITE_CONFIG', '${LT_SUITE_CONFIG}'):
        sandbox[1]['LT_SUITE_CONFIG'] = value
        assert plan(sandbox, None, 'workspace=${Y}')['config_source'] == 'none'


def test_config_lookup_matches_ltcore(sandbox):
    home, env = sandbox
    missing = home / 'missing.toml'
    env['LT_SUITE_CONFIG'] = str(missing)
    p = plan(sandbox)
    assert p['action'] == 'refuse' and p['config'] == str(missing)
    env.pop('LT_SUITE_CONFIG')
    ws = home / 'lt-suite.toml'
    ws.write_text('[browser]\nadapter="auto"\n', encoding='utf-8', newline="\n")
    assert plan(sandbox)['config'] == str(ws)


@pytest.mark.parametrize('raw', [
    'browser = {}', 'browser.adapter = "manual-paste"', '\ufeff[browser]\r\nadapter="auto" # hello\r\n',
    "[browser]\nadapter = 'auto'\nchromium_user_data_dir = 'café'\n",
    '[other]\nx="""\n[browser]\nadapter="manual-paste"\n"""\n[browser]\nadapter="auto"',
    '[[other]]\nx={a=[1,2],b="[browser]"}\n[browser]\nadapter="auto"',
    '[[other]]\n[other.child]\nx=1\n[[other]]\n[other.child]\nx=2\n[browser]\nadapter="manual-paste"',
])
def test_toml_reader_supported_corpus(sandbox, raw):
    p = plan(sandbox, raw=raw)
    assert p['action'] != 'refuse', p['reason']
    expected = tomllib.loads(raw.lstrip('\ufeff')).get('browser', {})
    defaults = tomllib.loads((ROOT / 'shared/config.defaults.toml').read_text(encoding='utf-8'))['browser']
    assert p['browser'] == {k: expected.get(k, defaults[k]) for k in KEYS}


@pytest.mark.parametrize('raw', ['browser={adapter="auto"}', '[browser]\nadapter="auto"\nadapter="auto"',
    '[browser]\nadapter=3', '[browser]\nadapter="unterminated'])
def test_toml_reader_refuses_only_listed_forms(sandbox, raw):
    p = plan(sandbox, raw=raw)
    assert p['action'] == 'refuse'
    assert 'line ' in p['reason']


def test_status_file_fields(sandbox):
    plan(sandbox, {'adapter': 'manual-paste'})
    assert invoke(sandbox, 'via=../x', text='').returncode == 0
    files = list(sandbox[0].rglob('last-start-unknown.json'))
    assert len(files) == 1
    assert set(json.loads(files[0].read_text(encoding='utf-8'))) == {'time','lt_suite_version','via','config','config_source',
        'adapter','action','chromium','route','reason'}


def test_bootstrap_root_order(sandbox):
    home, env = sandbox
    roots = []
    for name in ('one', 'two'):
        root = home / name
        target = root / 'skills/lt-suite-setup/scripts/_shared/lt_chrome/lt-chrome.cjs'
        target.parent.mkdir(parents=True)
        target.write_text('exports.main=function(tags){process.stdout.write('+json.dumps(name)+')}', encoding='utf-8', newline="\n")
        roots.append(str(root))
    generated = json.loads((ROOT / '.mcp.json').read_text(encoding='utf-8'))['mcpServers']['lt-chrome']
    r = subprocess.run([NODE, '-e', generated['args'][1], '--', 'root='+str(home/'missing'),
                        *['root='+r for r in roots]], encoding='utf-8', env=env, cwd=home, capture_output=True, text=True)
    assert r.stdout == 'one' and r.returncode == 0


def test_bootstrap_text_is_cmd_safe():
    text = json.loads((ROOT / '.mcp.json').read_text(encoding='utf-8'))['mcpServers']['lt-chrome']['args'][1]
    assert len(text.encode()) < 4000
    assert not any(c in text for c in '"&|<>^%!\n\r')
    for name in ('mcp.json','mcp_config.json','gemini-extension.json'):
        assert json.loads((ROOT / name).read_text(encoding='utf-8'))['mcpServers']['lt-chrome']['args'][1] == text


@pytest.mark.parametrize('platform', ['linux','darwin','win32'])
@pytest.mark.parametrize('xdg', ['', 'relative', 'absolute'])
def test_platform_dirs_mirror_python(sandbox, platform, xdg):
    from ltcore import paths
    home, _ = sandbox
    h = str(home / 'synthetic')
    env = {'HOME': h}
    if xdg:
        env.update(XDG_CONFIG_HOME=(str(home / 'alternate/config') if xdg=='absolute' else 'relative'),
                   XDG_CACHE_HOME=(str(home / 'alternate/cache') if xdg=='absolute' else 'relative'))
    p = plan(sandbox, None, '--platform', platform, '--env-json', json.dumps(env), '--home', h)
    assert p['config_dir'] == str(paths.config_dir(platform, env, h))
    assert p['cache_dir'] == str(paths.cache_dir(platform, env, h))


@pytest.fixture
def setup_module(sandbox, monkeypatch):
    scripts = ROOT / 'skills/lt-suite-setup/scripts'
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location('ltchrome_setup', scripts / 'setup.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.chdir(sandbox[0])
    for k in ('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','XDG_CONFIG_HOME','XDG_CACHE_HOME'):
        monkeypatch.setenv(k, sandbox[1][k])
    monkeypatch.delenv('CHROME_CONFIG_HOME', raising=False)
    return mod


@pytest.mark.parametrize('runtime', ['node', 'python'])
def test_setup_run_decodes_utf8_under_cp1252(sandbox, setup_module, monkeypatch, runtime):
    monkeypatch.setattr(subprocess, '_text_encoding', lambda: 'cp1252')
    argv = ([NODE, '-e', "process.stdout.write('caf\\u00e9-\\u6f22\\u5b57');"
             "process.stderr.write('caf\\u00e9')"] if runtime == 'node' else
            [sys.executable, '-c', "import sys; sys.stdout.write('caf\\u00e9-\\u6f22\\u5b57');"
             "sys.stderr.write('caf\\u00e9')"])
    env = dict(sandbox[1], PYTHONIOENCODING='cp1252')
    code, stdout, stderr = setup_module.run(argv, env=env, cwd=sandbox[0])
    assert code == 0
    assert stdout == 'caf\u00e9-\u6f22\u5b57'
    assert stderr == 'caf\u00e9'
    assert env['PYTHONIOENCODING'] == 'cp1252'


def test_lt_chrome_snippet_and_install(sandbox, setup_module, capsys):
    setup = setup_module
    assert setup.main(['lt-chrome','snippet','--host','codex']) == 0
    cfg = tomllib.loads(capsys.readouterr().out)['mcp_servers']['lt-chrome']
    assert cfg['command'] == 'node'
    assert cfg['startup_timeout_sec'] == 30
    assert cfg['default_tools_approval_mode'] == 'prompt'
    assert cfg['enabled_tools'] == ['list_pages','select_page','navigate_page','evaluate_script','take_screenshot']
    assert cfg['env_vars'] == ['LT_SUITE_CONFIG','XDG_CONFIG_HOME','XDG_CACHE_HOME','APPDATA','LOCALAPPDATA']
    assert setup.main(['lt-chrome','install']) == 0
    target = Path(capsys.readouterr().out.strip())
    assert target.read_bytes() == setup.chrome_launcher().read_bytes()
    if os.name != 'nt':
        assert target.stat().st_mode & 0o777 == 0o644
    target.unlink()
    target.symlink_to(sandbox[0] / 'absent')
    assert setup.main(['lt-chrome','install']) == 1
    assert target.is_symlink()


@pytest.mark.parametrize('adapter', ['claude-in-chrome','manual-paste','playwright-mcp'])
def test_doctor_quiet_browser_lines(sandbox, setup_module, monkeypatch, adapter):
    setup = setup_module
    plan(sandbox, {'adapter':adapter, 'chromium':'brave'})
    monkeypatch.setenv('LT_SUITE_CONFIG', sandbox[1]['LT_SUITE_CONFIG'])
    cfg = config_core().load()
    calls = []
    original = setup.run
    def checked(argv, **kw):
        calls.append(argv)
        assert not any('npx' in str(x) for x in argv)
        return original(argv, **kw)
    monkeypatch.setattr(setup,'run',checked)
    results = setup.check_browser({'cfg':cfg})
    assert not any(r.status=='FAIL' for r in results)
    assert any('lt-chrome serves no tools' in r.text for r in results)
    assert not any('DevToolsActivePort' in r.text for r in results)


@pytest.mark.parametrize('browser,content,expected', [
    ('other',None,'no DevToolsActivePort'), ('chrome','9222\n/devtools/browser/abcd-123\n','DevToolsActivePort found, port 9222'),
    ('chrome','9222\n@example.invalid/x\n','unexpected second line'),
    ('other','9222\n/devtools/browser/abcd-123\n','DevToolsActivePort found, port 9222')])
def test_doctor_browser_lines(sandbox, setup_module, monkeypatch, browser, content, expected):
    folder = sandbox[0] / 'profile'
    folder.mkdir()
    if content: (folder/'DevToolsActivePort').write_text(content, encoding='utf-8', newline="\n")
    plan(sandbox, {'adapter':'auto','chromium':browser,'chromium_user_data_dir':str(folder)})
    monkeypatch.setenv('LT_SUITE_CONFIG', sandbox[1]['LT_SUITE_CONFIG'])
    results = setup_module.check_browser({'cfg':config_core().load()})
    assert any(expected in r.text for r in results), [r.text for r in results]
    if '@example' in (content or ''):
        assert any(r.status=='FAIL' for r in results)
        assert not any('@example' in r.text for r in results)


def test_setup_plan_hides_url(sandbox, setup_module, capsys):
    p = plan(sandbox, {'devtools_url':'http://127.0.0.1:9222'})
    assert setup_module.main(['lt-chrome','plan','--config',p['config'],'--json']) == 0
    output = capsys.readouterr().out
    assert 'http://127.0.0.1:9222' not in output
    assert json.loads(output)['action'] == 'start'


@pytest.mark.parametrize('platform', ['linux','darwin','win32'])
def test_chromium_choices_map_to_folders(sandbox, platform):
    # Default folder and channel mapping must not accidentally launch another browser.
    home, env = sandbox
    for browser in ('chrome','chrome-beta','chrome-dev','chrome-canary','chromium','edge','brave','vivaldi','other'):
        values = {'chromium':browser}
        if browser == 'other': values['chromium_user_data_dir'] = str(home/'custom')
        p = plan(sandbox, values, '--platform',platform)
        assert p['action'] == 'start', p['reason']
        if browser.startswith('chrome') and browser != 'chromium':
            assert 'chrome' in p['profile_dir'].lower()
        else:
            expected = {'chromium':'Chromium' if platform!='linux' else 'chromium',
                'edge':'Microsoft' if platform!='linux' else 'microsoft-edge',
                'brave':'BraveSoftware','vivaldi':'Vivaldi' if platform!='linux' else 'vivaldi',
                'other':'custom'}[browser]
            assert expected in p['profile_dir']


@pytest.mark.parametrize('which', ['examples/configs/minimal.toml','examples/usyd-md/config.toml','shared/config.defaults.toml'])
def test_shipped_toml_reader_corpus(sandbox, which):
    raw = (ROOT/which).read_text(encoding='utf-8')
    assert plan(sandbox, raw=raw)['action'] != 'refuse'
    doc = tomllib.loads(raw)
    assert plan(sandbox, raw=raw)['browser'] == {k:doc.get('browser',{}).get(k, config_core().defaults()[0]['browser'][k]) for k in KEYS}


def test_tomlw_reader_corpus(sandbox):
    from ltcore import tomlw
    core = config_core()
    doc = core.defaults()[0]
    doc['browser']['chromium_user_data_dir'] = 'café/space (path)'
    assert plan(sandbox, raw=tomlw.dumps(doc))['action'] == 'start'
    assert plan(sandbox, raw=tomlw.dumps({'browser':{}}))['action'] == 'start'


def test_pins_match_plugin_toml_and_setup(setup_module):
    pins = json.loads(subprocess.check_output([NODE,str(LAUNCHER),'--print-pins'],encoding='utf-8', text=True))
    source = tomllib.loads((ROOT/'packaging/plugin.toml').read_text(encoding='utf-8'))
    schema = json.loads((ROOT/'shared/schemas/config.schema.json').read_text(encoding='utf-8'))
    assert pins == {k:source['lt_chrome'][k] for k in ('node_gate',)} | {
        'lt_suite_version':source['version'], 'browser_keys':sorted(schema['properties']['browser']['properties'])}
    assert setup_module.CHROME_HOST_DATA['browser_keys'] == pins['browser_keys']


@pytest.mark.parametrize('host', ['cursor','vscode','copilot','gemini-settings','antigravity'])
def test_host_snippets_keep_filters(setup_module, host, capsys):
    assert setup_module.main(['lt-chrome','snippet','--host',host]) == 0
    d = json.loads(capsys.readouterr().out)
    entry = d.get('servers', d.get('mcpServers'))['lt-chrome']
    assert entry['command'] == 'node'
    if host in ('gemini-settings','antigravity'):
        assert 'click_at' in entry['excludeTools' if host=='gemini-settings' else 'disabledTools']
    if host == 'gemini-settings':
        assert entry['trust'] is False


def test_doctor_unused_browser_folder_is_not_read(sandbox, setup_module, monkeypatch):
    p = plan(sandbox, {'adapter':'claude-in-chrome','chromium':'brave'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    folder = Path(sandbox[1]['XDG_CONFIG_HOME'])/'BraveSoftware/Brave-Browser'
    folder.mkdir(parents=True)
    (folder/'DevToolsActivePort').write_text('9222\n@example.invalid/x\n', encoding='utf-8', newline="\n")
    lines = setup_module.check_browser({'cfg':config_core().load()})
    assert not any('DevToolsActivePort' in r.text or r.status=='FAIL' for r in lines)


def test_doctor_probe_follows_no_redirects(setup_module):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    class Stub(BaseHTTPRequestHandler):
        websocket = 'ws://127.0.0.1:9222/devtools/browser/stub'
        redirect = False
        def log_message(self,*args): pass
        def do_GET(self):
            if self.redirect:
                self.send_response(302); self.send_header('Location','http://192.0.2.1:9/'); self.end_headers()
            else:
                self.send_response(200); self.end_headers()
                self.wfile.write(json.dumps({'webSocketDebuggerUrl':self.websocket}).encode())
    server = HTTPServer(('127.0.0.1',0),Stub)
    worker = Thread(target=server.serve_forever,daemon=True); worker.start()
    url = 'http://127.0.0.1:'+str(server.server_port)
    try:
        assert setup_module.probe_devtools(url).status == 'PASS'
        Stub.websocket='ws://192.0.2.1:9/x'
        assert setup_module.probe_devtools(url).status == 'FAIL'
        Stub.redirect=True
        assert setup_module.probe_devtools(url).status == 'FAIL'
    finally:
        server.shutdown(); server.server_close(); worker.join()


def test_doctor_invalid_url_never_echoes(sandbox, setup_module, monkeypatch, capsys):
    p = plan(sandbox, {'devtools_url':'http://u:synthetic-password@10.0.0.1:9222'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    for as_json in ([],['--json']):
        assert setup_module.main(['doctor',*as_json]) == 1
        output = capsys.readouterr()
        assert 'synthetic-password' not in output.out+output.err
        assert '10.0.0.1' not in output.out+output.err


def test_doctor_reports_config_mismatch_and_old_stable_launcher(sandbox, setup_module, monkeypatch):
    p = plan(sandbox, {'adapter':'manual-paste'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    folder=Path(p['cache_dir'])/'lt-chrome'; folder.mkdir(parents=True)
    (folder/'last-start-test.json').write_text(json.dumps({'config':str(sandbox[0]/'different.toml'),'action':'serve-none','via':'test','time':'synthetic'}), encoding='utf-8', newline="\n")
    stable=Path(p['config_dir'])/'lt-chrome.cjs'; stable.parent.mkdir(parents=True)
    stable.write_text("process.stdout.write(JSON.stringify({lt_suite_version:'0.0.0'}))", encoding='utf-8', newline="\n")
    results = setup_module.check_browser({'cfg':config_core().load()})
    assert any(r.status=='WARN' and 'another folder' in r.text for r in results)
    assert any(r.status=='WARN' and 'lt-chrome install' in r.text for r in results)


def test_plan_overrides_do_not_affect_runtime(sandbox):
    plan(sandbox,{'adapter':'manual-paste'})
    result=invoke(sandbox,'--platform','win32','--home','ignored','--env-json','{}',text='')
    assert result.returncode == 0
    assert len(list(sandbox[0].rglob('last-start-unknown.json'))) == 1


@pytest.mark.parametrize('platform', ['linux','darwin','win32'])
def test_doctor_chrome_channel_profile_matches_puppeteer(sandbox, platform):
    env=sandbox[1]
    p=plan(sandbox, {'chromium':'chrome-dev'},'--platform',platform)
    suffix={'linux':'google-chrome-unstable','darwin':'Google/Chrome Dev','win32':'Google/Chrome Dev/User Data'}[platform]
    assert p['profile_dir'].replace('\\','/').endswith(suffix)
    if platform=='linux' and os.name != 'nt':
        env['CHROME_CONFIG_HOME']='relative-chrome'
        p=plan(sandbox, {'chromium':'chrome'},'--platform',platform)
        assert p['profile_dir']==str(sandbox[0]/'relative-chrome/google-chrome')


def test_doctor_detects_stale_node_gate_in_stable_launcher(sandbox, setup_module, monkeypatch):
    p=plan(sandbox, {'adapter':'manual-paste'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    pins=json.loads(subprocess.check_output([NODE,str(LAUNCHER),'--print-pins'],encoding='utf-8', text=True))
    pins['node_gate']={'min_major':18}
    stable=Path(p['config_dir'])/'lt-chrome.cjs'; stable.parent.mkdir(parents=True)
    stable.write_text('process.stdout.write('+json.dumps(json.dumps(pins))+')', encoding='utf-8', newline="\n")
    results=setup_module.check_browser({'cfg':config_core().load()})
    assert any(r.status=='WARN' and 'lt-chrome install' in r.text for r in results)


def test_doctor_compares_hidden_url_readings_exactly(sandbox, setup_module, monkeypatch):
    p=plan(sandbox, {'adapter':'auto','devtools_url':'http://127.0.0.1:9222'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    original=setup_module.chrome_plan
    def different_url(config_path):
        result=original(config_path)
        import hashlib
        result['devtools_url_sha256']=hashlib.sha256(b'http://127.0.0.1:9333').hexdigest()
        return result
    monkeypatch.setattr(setup_module,'chrome_plan',different_url)
    results=setup_module.check_browser({'cfg':config_core().load()})
    assert any(r.status=='FAIL' and 'for browser.devtools_url' in r.text for r in results)
    assert not any('http://127.0.0.1' in r.text for r in results)


def test_doctor_missing_node_is_actionable(sandbox, setup_module, monkeypatch):
    p=plan(sandbox, {'adapter':'manual-paste'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    original=setup_module.shutil.which
    monkeypatch.setattr(setup_module.shutil,'which',lambda name:None if name=='node' else original(name))
    results=setup_module.check_browser({'cfg':config_core().load()})
    assert any(r.status=='WARN' and 'no node on PATH' in r.text for r in results)


def test_doctor_old_node_fails(sandbox, setup_module, monkeypatch):
    p=plan(sandbox, {'adapter':'auto'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    original=setup_module.chrome_plan
    def old_node(config_path):
        result=original(config_path)
        result.update(node_version='20.18.0', action='refuse', reason='Node too old')
        return result
    monkeypatch.setattr(setup_module,'chrome_plan',old_node)
    results=setup_module.check_browser({'cfg':config_core().load()})
    assert any(r.status=='FAIL' and 'node 20.18.0 is too old' in r.text for r in results)
    assert all('install Node.js' in r.fix for r in results if r.status=='FAIL')


def test_doctor_http_probe_requires_explicit_flag(sandbox, setup_module, monkeypatch):
    p=plan(sandbox, {'adapter':'auto','devtools_url':'http://127.0.0.1:9222'})
    monkeypatch.setenv('LT_SUITE_CONFIG',p['config'])
    calls=[]
    def stub(url):
        calls.append(url)
        return setup_module.Result('browser','PASS','synthetic probe')
    monkeypatch.setattr(setup_module,'probe_devtools',stub)
    cfg=config_core().load()
    setup_module.check_browser({'cfg':cfg})
    assert not calls
    results=setup_module.check_browser({'cfg':cfg,'probe_devtools':True})
    assert calls==['http://127.0.0.1:9222']
    assert any('browser-url on loopback port 9222' in r.text for r in results)
    assert not any(r.status=='FAIL' for r in results)


@pytest.mark.parametrize('key', KEYS)
@pytest.mark.parametrize('table', [False, True])
def test_scalar_browser_descendants_refused(sandbox, key, table):
    raw = ('[browser]\n' if table else 'browser.') + key + '.mode="manual-paste"\n'
    p = plan(sandbox, raw=raw)
    assert p['action'] == 'refuse'
    assert 'line ' in p['reason']
    assert 'manual-paste' not in p['reason']
    with pytest.raises(config_core().ConfigError):
        config_core().load(p['config'])


@pytest.mark.parametrize('override', [None, 'flag', 'env'])
def test_doctor_preserves_workspace_quiet_rule(sandbox, setup_module, monkeypatch, override):
    home, env = sandbox
    from ltcore import paths
    platform_config = paths.config_dir(environ=env) / 'config.toml'
    platform_config.parent.mkdir(parents=True)
    platform_config.write_text('[browser]\nadapter="manual-paste"\n', encoding='utf-8', newline="\n")
    workspace = home / 'lt-suite.toml'
    workspace.write_text('[browser]\nadapter="auto"\n', encoding='utf-8', newline="\n")
    monkeypatch.delenv('LT_SUITE_CONFIG', raising=False)
    if override == 'env':
        monkeypatch.setenv('LT_SUITE_CONFIG', str(workspace))
    ctx = {'cfg': config_core().load(str(workspace) if override == 'flag' else None)}
    if override == 'flag':
        ctx['config'] = str(workspace)
    results = setup_module.check_browser(ctx)
    action = 'start' if override else 'serve-none'
    assert any('lt-chrome plan: ' + action in r.text for r in results)


@pytest.mark.skipif(sys.platform != 'linux', reason='Puppeteer Linux config environment')
@pytest.mark.parametrize('variable', ['CHROME_CONFIG_HOME', 'XDG_CONFIG_HOME'])
def test_doctor_relative_chrome_profile_uses_cwd(sandbox, setup_module, monkeypatch, variable):
    home, env = sandbox
    p = plan(sandbox, {'chromium': 'chrome'})
    monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
    monkeypatch.setenv(variable, 'relative-chrome')
    profile = home / 'relative-chrome/google-chrome'
    profile.mkdir(parents=True)
    (profile / 'DevToolsActivePort').write_text('9222\n@example.invalid/x\n', encoding='utf-8', newline="\n")
    results = setup_module.check_browser({'cfg': config_core().load()})
    assert any(r.status == 'FAIL' and 'unexpected second line' in r.text for r in results)
    assert setup_module.chrome_plan()['profile_dir'] == str(profile)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX account lookup')
@pytest.mark.parametrize('platform', ['linux', 'darwin'])
def test_named_user_profile_matches_ltcore(sandbox, setup_module, monkeypatch, platform):
    import pwd
    from types import SimpleNamespace
    home, env = sandbox
    account_home = home / 'synthetic-account'
    monkeypatch.setattr(pwd, 'getpwnam', lambda name: SimpleNamespace(pw_dir=str(account_home)))
    hook = home / 'account-hook.cjs'
    hook.write_text('''const cp=require('child_process');
cp.execFileSync=function(command,args){
 if(command==='getent' && args.join(' ')==='passwd -- ltchrome-fixture-user')
   return 'ltchrome-fixture-user:x:12345:12345::'+process.env.FIXTURE_ACCOUNT_HOME+':/bin/sh\\n';
 if(command==='dscacheutil' && args.join(' ')==='-q user -a name ltchrome-fixture-user')
   return 'dir: '+process.env.FIXTURE_ACCOUNT_HOME+'\\n';
 throw Error('unexpected account lookup');
};''', encoding='utf-8', newline="\n")
    env.update(NODE_OPTIONS='--require=' + str(hook), FIXTURE_ACCOUNT_HOME=str(account_home))
    monkeypatch.setenv('NODE_OPTIONS', env['NODE_OPTIONS'])
    monkeypatch.setenv('FIXTURE_ACCOUNT_HOME', str(account_home))
    p = plan(sandbox, {'chromium_user_data_dir': '~ltchrome-fixture-user/profile'},
             '--platform', platform)
    monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
    cfg = config_core().load()
    assert p['profile_dir'] == cfg.get('browser.chromium_user_data_dir')
    results = setup_module.check_browser({'cfg': cfg})
    assert not any(r.status == 'FAIL' for r in results)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX account lookup and path semantics')
@pytest.mark.parametrize('unknown', [False, True])
def test_named_user_lookup_failure_is_safe(sandbox, unknown):
    home, env = sandbox
    hook = home / 'missing-account-hook.cjs'
    hook.write_text("require('child_process').execFileSync=function(){const e=Error('private lookup error');"
                    + ("e.status=2;" if unknown else "e.code='ENOENT';") + "throw e};", encoding='utf-8', newline="\n")
    env['NODE_OPTIONS'] = '--require=' + str(hook)
    p = plan(sandbox, {'chromium_user_data_dir': '~ltchrome-fixture-user/profile'},
             '--platform', 'linux')
    assert p['action'] == ('start' if unknown else 'refuse')
    if unknown:
        assert p['profile_dir'] == str(home / '~ltchrome-fixture-user/profile')
    else:
        assert 'use an absolute folder' in p['reason']
        assert 'private lookup error' not in p['reason']


@pytest.mark.parametrize('folder', [r'~\AppData\Local\Custom', '~/Custom',
                                     r'~ltchrome-fixture-user\Custom'])
@pytest.mark.parametrize('profile_env', ['USERPROFILE', 'HOMEPATH'])
def test_windows_profile_tilde_matches_ltcore(sandbox, monkeypatch, folder, profile_env):
    import ntpath
    home = r'C:\synthetic\ltchrome-fixture-user'
    env = {'USERNAME': 'ltchrome-fixture-user', 'HOME': r'C:\ignored'}
    if profile_env == 'USERPROFILE':
        env['USERPROFILE'] = home
    else:
        env.update(HOMEDRIVE='C:', HOMEPATH=r'\synthetic\ltchrome-fixture-user')
    for name in ('USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'USERNAME', 'HOME'):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    plan_env = {k: v for k, v in sandbox[1].items()
                if k not in ('USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'USERNAME', 'HOME')}
    plan_env['LT_SUITE_CONFIG'] = str(sandbox[0] / 'chosen.toml')
    p = plan(sandbox, {'chromium_user_data_dir': folder}, '--platform', 'win32',
             '--env-json', json.dumps(dict(plan_env, **env)))
    expected = ntpath.normpath(ntpath.expanduser(folder))
    assert p['profile_dir'] == expected


def test_doctor_compares_effective_profile_path(sandbox, setup_module, monkeypatch):
    p = plan(sandbox, {'chromium_user_data_dir': 'synthetic-profile'})
    monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
    original = setup_module.chrome_plan
    def wrong_profile(config_path=None):
        result = original(config_path)
        result['profile_dir'] = str(sandbox[0] / 'wrong-profile')
        return result
    monkeypatch.setattr(setup_module, 'chrome_plan', wrong_profile)
    results = setup_module.check_browser({'cfg': config_core().load()})
    assert any(r.status == 'FAIL' and 'for browser.chromium_user_data_dir' in r.text for r in results)


def test_windows_profile_tilde_preserves_drive_root(sandbox):
    env = dict(sandbox[1], USERPROFILE='C:\\', LT_SUITE_CONFIG=str(sandbox[0] / 'chosen.toml'))
    p = plan(sandbox, {'chromium_user_data_dir': '~'}, '--platform', 'win32',
             '--env-json', json.dumps(env))
    assert p['profile_dir'] == 'C:\\'

@pytest.mark.parametrize('raw', [
    '[browser]\nadaptr="manual-paste"\n',
    '[browser]\nsettings.adapter="manual-paste"\n',
    'browser.settings.adapter="manual-paste"\n',
    '[browser]\n"settings.adapter"="manual-paste"\n',
    '[browser]\nsettings={adapter="manual-paste"}\n',
    '[browser]\ntransport.mode="download"\n',
])
def test_unknown_browser_keys_refuse_without_spawning(sandbox, raw):
    # A misspelled quiet setting must never silently start a browser server.
    p = plan(sandbox, raw=raw)
    assert p['action'] == 'refuse', p
    hook = sandbox[0] / 'no-spawn.cjs'
    hook.write_text("require('child_process').spawn=function(){throw Error('unexpected server startup')}", encoding='utf-8', newline="\n")
    sandbox[1]['NODE_OPTIONS'] = '--require=' + str(hook)
    result = invoke(sandbox, text='')
    assert result.returncode == 0, result.stderr
    assert 'did not start' in result.stderr
    assert 'manual-paste' not in result.stderr


def test_known_browser_keys_and_other_profile_remain_supported(sandbox):
    p = plan(sandbox, raw='[browser]\nchromium="other"\nchromium_user_data_dir="custom"\n'
             'transport="download"\nsink_port=8731\nlib_mode="inline"\nlib_port=8733\njs_tmp_dir=""\n')
    assert p['action'] == 'start', p['reason']
    assert p['profile_dir'] == str(sandbox[0] / 'custom')


@pytest.mark.parametrize('value,config,profile,action', [
    (r'~\lt-suite\config.toml', r'C:\synthetic\Synthetic\lt-suite\config.toml', '', 'serve-none'),
    (r'D:\configuration\config.toml', r'D:\configuration\config.toml', r'\profile', 'start'),
    (r'D:\configuration\config.toml', r'D:\configuration\config.toml', r'D:profile', 'refuse'),
    (r'D:\configuration\config.toml', r'D:\configuration\config.toml', r'C:profile', 'refuse'),
])
def test_windows_config_and_profile_path_resolution(sandbox, value, config, profile, action):
    home, env = sandbox
    hook = home / 'windows-files.cjs'
    raw = '[browser]\n' + ('chromium_user_data_dir=' + json.dumps(profile) if profile else 'adapter="manual-paste"')
    # Only fake the Windows filesystem boundary. The real launcher resolves paths.
    hook.write_text("const fs=require('fs'),read=fs.readFileSync;"
        "fs.readFileSync=function(p,...a){if(String(p).endsWith('.toml')){"
        "if(p===" + json.dumps(config) + ")return " + json.dumps(raw) + ";"
        "throw Object.assign(Error('missing synthetic config'),{code:'ENOENT'})}return read(p,...a)};"
        "fs.mkdirSync=()=>{};fs.writeFileSync=()=>{};",
        encoding='utf-8', newline='\n')
    env['NODE_OPTIONS'] = '--require=' + str(hook)
    plan_env = dict(USERPROFILE=r'C:\synthetic\Synthetic', APPDATA=r'C:\Roaming',
                    LOCALAPPDATA=r'C:\Local', LT_SUITE_CONFIG=value)
    result = invoke(sandbox, '--plan', '--platform', 'win32', '--env-json', json.dumps(plan_env),
                    '--cwd', r'C:\agent')
    assert result.returncode == 0, result.stderr
    p = json.loads(result.stdout)
    assert p['action'] == action, p['reason']
    assert p['config'] == config
    if profile == r'\profile':
        assert p['profile_dir'] == r'D:\profile'
    if action == 'refuse':
        assert 'drive-relative' in p['reason']


@pytest.mark.parametrize('adapter, warns', [('auto', True), ('chrome-devtools-mcp', True), ('manual-paste', False)])
def test_doctor_warns_when_stable_launcher_is_missing(sandbox, setup_module, monkeypatch, adapter, warns):
    p = plan(sandbox, {'adapter': adapter})
    monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
    stable = Path(p['config_dir']) / 'lt-chrome.cjs'
    message = 'no stable launcher at %s; run setup.py lt-chrome install' % stable
    results = setup_module.check_browser({'cfg': config_core().load()})
    assert any(r.status == 'WARN' and r.text.startswith(message) for r in results) is warns
    assert setup_module.main(['lt-chrome', 'install']) == 0
    results = setup_module.check_browser({'cfg': config_core().load()})
    assert not any('stable launcher' in r.text for r in results)


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _devtools_handler():
    from http.server import BaseHTTPRequestHandler
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'webSocketDebuggerUrl': 'ws://%s/devtools/browser/synthetic' % self.headers['Host']}).encode()
            self.send_response(200 if self.path == '/json/version' else 404)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def address_string(self):
            return 'synthetic'
        def log_message(self, *args):
            pass
    return Handler


@pytest.mark.skipif(sys.platform == 'win32' or not hasattr(__import__('socket'), 'AF_UNIX'),
                    reason='lt-chrome refuses sockets on Windows; Unix sockets unavailable')
@pytest.mark.parametrize('state', ['missing', 'file', 'socket', 'direct'])
def test_doctor_reports_devtools_socket_state(sandbox, setup_module, monkeypatch, state):
    import socketserver
    import tempfile
    import threading
    from http.server import ThreadingHTTPServer
    # AF_UNIX paths stay short; pytest's tmp_path can pass the 104-byte limit.
    folder = Path(tempfile.mkdtemp(prefix='ltc-'))
    target, servers = folder / 'devtools.sock', []
    try:
        port = _free_port()
        if state == 'file':
            target.write_text('', encoding='utf-8', newline='\n')
        if state == 'socket':
            servers.append(socketserver.ThreadingUnixStreamServer(str(target), _devtools_handler()))
        if state == 'direct':
            servers.append(ThreadingHTTPServer(('127.0.0.1', 0), _devtools_handler()))
            port = servers[-1].server_address[1]
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        p = plan(sandbox, {'adapter': 'auto', 'devtools_url': 'http://127.0.0.1:%d' % port, 'devtools_socket': str(target)})
        monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
        results = setup_module.check_browser({'cfg': config_core().load()})
        lines = [(r.status, r.text) for r in results]
        if state == 'missing':
            assert ('WARN', 'browser.devtools_socket: no socket at %s; a sandboxed agent reaches the browser only after '
                    'the host socket proxy creates it and the sandbox mounts it' % target) in lines
            assert any(s == 'FAIL' and 'no socket exists at' in t for s, t in lines), lines
        elif state == 'file':
            assert ('FAIL', 'browser.devtools_socket: %s is not a Unix socket' % target) in lines
        elif state == 'socket':
            assert ('PASS', 'browser.devtools_socket %s is a socket' % target) in lines
            assert p['route'] == 'socket' and p['action'] == 'start'
            assert any(s == 'PASS' and t.startswith('route socket:') for s, t in lines), lines
        else:
            assert ('WARN', 'browser.devtools_socket: no socket at %s; a sandboxed agent reaches the browser only after '
                    'the host socket proxy creates it and the sandbox mounts it' % target) in lines
            assert p['route'] == 'direct' and p['action'] == 'start'
            assert any(s == 'PASS' and t.startswith('route direct:') for s, t in lines), lines
        if p['action'] == 'start':
            assert not any('for browser.devtools_socket' in t for _, t in lines), lines
        assert not any('127.0.0.1:%d' % port in t for _, t in lines)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        shutil.rmtree(folder, ignore_errors=True)


@pytest.mark.skipif(sys.platform == 'win32', reason='Unix sockets only')
def test_doctor_accepts_dot_segments_in_a_relative_socket_path(sandbox, setup_module, monkeypatch):
    # The launcher keeps "./" and "//"; doctor must compare the same file, not the same text.
    p = plan(sandbox, {'adapter': 'auto', 'devtools_url': 'http://127.0.0.1:%d' % _free_port(), 'devtools_socket': './run//devtools.sock'})
    monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
    lines = [(r.status, r.text) for r in setup_module.check_browser({'cfg': config_core().load()})]
    assert not any('for browser.devtools_socket' in t for _, t in lines), lines


@pytest.mark.skipif(sys.platform == 'win32' or not hasattr(__import__('socket'), 'AF_UNIX'),
                    reason='lt-chrome refuses sockets on Windows; Unix sockets unavailable')
@pytest.mark.parametrize('case', ['open-folder', 'open-ancestor', 'long-path'])
def test_doctor_fails_unsafe_or_long_socket_paths(sandbox, setup_module, monkeypatch, case):
    import socket as socketmod
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix='ltc-'))
    try:
        if case in ('open-folder', 'open-ancestor'):
            inner = folder if case == 'open-folder' else folder / 'in'
            inner.mkdir(mode=0o700, exist_ok=True)
            target = inner / 'devtools.sock'
            server = socketmod.socket(socketmod.AF_UNIX)
            server.bind(str(target))
            folder.chmod(0o777)
        else:
            target = folder / ('d' * 120) / 'devtools.sock'
        p = plan(sandbox, {'adapter': 'auto', 'devtools_url': 'http://127.0.0.1:%d' % _free_port(), 'devtools_socket': str(target)})
        monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
        lines = [(r.status, r.text) for r in setup_module.check_browser({'cfg': config_core().load()})]
        if case in ('open-folder', 'open-ancestor'):
            assert ('FAIL', 'browser.devtools_socket: %s is writable by other accounts; keep the socket in a folder only your account can change' % folder) in lines
            server.close()
        else:
            assert p['action'] == 'refuse' and p['route'] == 'socket'
            limit = 103 if sys.platform == 'darwin' else 107
            assert ('FAIL', 'browser.devtools_socket: %s is longer than a Unix socket path allows (%d bytes)' % (target, limit)) in lines
    finally:
        folder.chmod(0o700)
        shutil.rmtree(folder, ignore_errors=True)


def test_doctor_names_route_and_reason_of_a_refused_start(sandbox, setup_module, monkeypatch):
    p = plan(sandbox, {'adapter': 'auto'})
    monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
    records = Path(p['cache_dir']) / 'lt-chrome'
    records.mkdir(parents=True, exist_ok=True)
    (records / 'last-start-codex.json').write_text(json.dumps({
        'time': '2026-11-01T10:00:00Z', 'via': 'codex', 'config': p['config'], 'action': 'refuse',
        'route': 'socket', 'reason': 'browser.devtools_socket: the socket does not reach a DevTools listener'}),
        encoding='utf-8', newline='\n')
    lines = [(r.status, r.text) for r in setup_module.check_browser({'cfg': config_core().load()})]
    assert ('WARN', 'lt-chrome last start via codex at 2026-11-01T10:00:00Z: refused on route socket: '
            'browser.devtools_socket: the socket does not reach a DevTools listener') in lines


@pytest.mark.skipif(sys.platform == 'win32' or not hasattr(__import__('socket'), 'AF_UNIX'),
                    reason='lt-chrome refuses sockets on Windows; Unix sockets unavailable')
def test_doctor_checks_where_a_symlinked_socket_points(sandbox, setup_module, monkeypatch):
    import socket as socketmod
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix='ltc-'))
    try:
        (folder / 'safe').mkdir(mode=0o700)
        (folder / 'open').mkdir(mode=0o700)
        real = folder / 'open' / 'real.sock'
        server = socketmod.socket(socketmod.AF_UNIX)
        server.bind(str(real))
        (folder / 'open').chmod(0o777)
        link = folder / 'safe' / 'devtools.sock'
        link.symlink_to(real)
        p = plan(sandbox, {'adapter': 'auto', 'devtools_url': 'http://127.0.0.1:%d' % _free_port(), 'devtools_socket': str(link)})
        monkeypatch.setenv('LT_SUITE_CONFIG', p['config'])
        lines = [(r.status, r.text) for r in setup_module.check_browser({'cfg': config_core().load()})]
        # The link's target folder is found by resolving it; on macOS that spells /var as /private/var.
        opened = os.path.realpath(folder / 'open')
        assert ('FAIL', 'browser.devtools_socket: %s is writable by other accounts; keep the socket in a folder only your account can change' % opened) in lines
        server.close()
    finally:
        (folder / 'open').chmod(0o700)
        shutil.rmtree(folder, ignore_errors=True)
