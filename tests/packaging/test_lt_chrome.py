# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""List MCP tools only. No test invokes a browser tool or reads a real profile."""
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import tempfile
import threading
import time

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER_TOOLS = {'evaluate_script', 'list_pages', 'navigate_page', 'select_page', 'take_screenshot'}


def isolated_env(home):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('LT_SUITE_', 'CHROME_', 'XDG_'))
           and k not in ('APPDATA','LOCALAPPDATA','PLUGIN_DATA')}
    env.update(HOME=str(home), USERPROFILE=str(home), XDG_CONFIG_HOME=str(home/'config'),
               XDG_CACHE_HOME=str(home/'cache'), APPDATA=str(home/'roaming'), LOCALAPPDATA=str(home/'local'))
    return env


def command_for(root):
    """The command each host starts, with root as the plugin folder it passes."""
    entry = json.loads((REPO/'.mcp.json').read_text(encoding='utf-8'))['mcpServers']['lt-chrome']
    return [shutil.which('node'), *(a.replace('${CLAUDE_PLUGIN_ROOT}', str(root)) for a in entry['args'])]


def probe(command, cwd, env):
    """Initialize and list tools, then close the host's stdin and require clean exit."""
    with tempfile.TemporaryFile() as stderr:
        process = subprocess.Popen(command, encoding='utf-8', cwd=cwd, env=env, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=stderr, text=True, bufsize=1)
        lines = queue.Queue()
        def read_lines():
            for line in process.stdout:
                lines.put(line)
            lines.put(None)
        reader = threading.Thread(target=read_lines, daemon=True)
        reader.start()
        def send(msg):
            process.stdin.write(json.dumps(msg)+'\n'); process.stdin.flush()
        def response(request_id):
            end = time.monotonic()+60
            while True:
                try:
                    line = lines.get(timeout=max(0,end-time.monotonic()))
                except queue.Empty:
                    stderr.seek(0)
                    pytest.fail('MCP response timed out: '+stderr.read().decode()[-1500:])
                if line is None:
                    stderr.seek(0)
                    pytest.fail('MCP exited before response: '+stderr.read().decode()[-1500:])
                item = json.loads(line)
                if item.get('id') == request_id:
                    assert 'error' not in item, item
                    return item['result']
        try:
            send(dict(jsonrpc='2.0', id=1, method='initialize', params={
                'protocolVersion':'2025-03-26', 'capabilities':{},
                'clientInfo':{'name':'lt-suite-tool-list-test','version':'1.0'}}))
            assert response(1)['protocolVersion']
            send(dict(jsonrpc='2.0', method='notifications/initialized'))
            send(dict(jsonrpc='2.0', id=2, method='tools/list', params={}))
            result = response(2)
            assert not result.get('nextCursor')
            names = {tool['name'] for tool in result['tools']}
            process.stdin.close()
            assert process.wait(timeout=30) == 0
            return names
        finally:
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)
            if not process.stdin.closed: process.stdin.close()
            reader.join(timeout=2)
            process.stdout.close()


def test_runtime_tools_list_equals_documented_set(tmp_path):
    # An empty PATH shows that the server starts no other program.
    assert probe(command_for(REPO), tmp_path, dict(isolated_env(tmp_path), PATH='')) == SERVER_TOOLS


@pytest.mark.parametrize('root, reason', [('${CLAUDE_PLUGIN_ROOT}', 'did not pass the plugin folder'),
                                          ('.', 'did not pass the plugin folder'), (None, 'no lt-chrome launcher')])
def test_start_without_a_launcher_names_the_setup_step(tmp_path, root, reason):
    # A relative folder or an environment variable must not select a launcher in the workspace.
    planted = tmp_path/'skills/lt-suite-setup/scripts/_shared/lt_chrome/lt-chrome.cjs'
    planted.parent.mkdir(parents=True)
    planted.write_text("throw new Error('planted launcher ran')", encoding='utf-8', newline="\n")
    env = dict(isolated_env(tmp_path), PATH='', CLAUDE_PLUGIN_ROOT=str(tmp_path), PLUGIN_ROOT=str(tmp_path))
    request = json.dumps(dict(jsonrpc='2.0', id=7, method='initialize', params={})) + '\n'
    result = subprocess.run(command_for(root or tmp_path/'absent'), input=request, encoding='utf-8', cwd=tmp_path,
                            env=env, capture_output=True, timeout=30)
    assert result.returncode == 1
    reply = json.loads(result.stdout)
    assert reply['id'] == 7
    message = reply['error']['message']
    assert message == result.stderr.strip()
    assert reason in message and 'setup.py lt-chrome install' in message and 'setup.py lt-chrome snippet' in message


def test_generated_mcp_json_quiet_end_to_end(tmp_path):
    env = isolated_env(tmp_path)
    config = tmp_path/'quiet.toml'
    config.write_text('[browser]\nadapter="claude-in-chrome"\n', encoding='utf-8', newline="\n")
    env.update(LT_SUITE_CONFIG=str(config), PATH='')
    assert probe(command_for(REPO), tmp_path, env) == set()


