"""Exercise Podman startup rendering and CLI helpers without a container engine."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / 'podman/entrypoint.d/19-astra-resolver.sh'
TEMPLATE = ROOT / 'podman/config/default.conf.template'


@pytest.mark.parametrize('nameservers,expected', [
    ('nameserver 10.89.0.1\n', 'resolver 10.89.0.1'),
    ('# comment\nnameserver 10.88.0.1\nnameserver fd00::1\n',
     'resolver 10.88.0.1 [fd00::1]'),
])
def test_proxy_uses_actual_container_dns(tmp_path, nameservers, expected):
    resolv = tmp_path / 'resolv.conf'
    resolv.write_text(nameservers)
    output = tmp_path / 'default.conf'
    subprocess.run(['sh', str(RENDER), str(resolv), str(output), str(TEMPLATE)], check=True)
    rendered = output.read_text()
    assert expected in rendered
    assert '127.0.0.11' not in rendered
    assert '__ASTRA_DNS_RESOLVERS__' not in rendered
    assert 'server api:8080 resolve;' in rendered
    assert 'location /astra/' in rendered
    assert 'proxy_pass http://astraweb/;' in rendered


def test_proxy_fails_clearly_without_dns(tmp_path):
    resolv = tmp_path / 'resolv.conf'
    resolv.write_text('search example.org\n')
    output = tmp_path / 'default.conf'
    result = subprocess.run(['sh', str(RENDER), str(resolv), str(output), str(TEMPLATE)],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert 'No DNS servers found' in result.stderr
    assert not output.exists()


@pytest.fixture
def mocked_tools(tmp_path, monkeypatch):
    tools = tmp_path / 'tools'
    tools.mkdir()
    log = tmp_path / 'calls.jsonl'
    stub = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ['PODMAN_TEST_LOG'], 'a') as f:
    f.write(json.dumps({'tool': Path(sys.argv[0]).name, 'args': args,
        'env': {k: os.getenv(k) for k in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'COMPOSE_FILE',
            'COMPOSE_PROJECT_NAME', 'ASTRA_HTTP_PORT', 'ASTRA_DATA_VOLUME')}}) + '\\n')
if args == ['version']:
    print('podman-compose version ' + os.getenv('PODMAN_TEST_VERSION', '1.6.0'))
if args == ['--version']:
    print('podman version ' + os.getenv('PODMAN_TEST_ENGINE_VERSION', '4.9.3'))
if args and args[0] == 'build' and os.getenv('PODMAN_TEST_FAIL_BUILD'):
    sys.exit(7)
'''
    for tool in ('podman', 'podman-compose'):
        path = tools / tool
        path.write_text(stub)
        path.chmod(0o755)
    monkeypatch.setenv('PATH', str(tools) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('PODMAN_TEST_LOG', str(log))
    return log


def calls(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


@pytest.mark.parametrize('mode', ['development', 'production'])
def test_compose_ignores_old_docker_profiles(tmp_path, monkeypatch, mocked_tools, mode):
    profile = tmp_path / 'profile.env'
    profile.write_text('ASTRA_API_KEY=example\n')
    monkeypatch.setenv('ASTRA_PODMAN_ENV_FILE', str(profile))
    for key, value in {'DOCKER_HOST': 'ssh://old-host', 'DOCKER_CONTEXT': 'black',
                       'COMPOSE_FILE': 'docker/docker-compose.yml',
                       'COMPOSE_PROJECT_NAME': 'astra', 'ASTRA_HTTP_PORT': '8080',
                       'ASTRA_DATA_VOLUME': 'astra_data'}.items():
        monkeypatch.setenv(key, value)
    subprocess.run([str(ROOT / 'podman/compose.sh'), mode, 'config'], cwd=tmp_path,
                   check=True, capture_output=True, text=True)
    invocation = calls(mocked_tools)[-1]
    args = invocation['args']
    assert '--in-pod=false' in args
    assert args[args.index('-p') + 1] == f'astra-podman-{mode}'
    assert str(ROOT / 'podman/podman-compose.yml') in args
    assert str(ROOT / f'podman/podman-compose.{mode}.yml') in args
    assert str(profile) in args
    assert all(value is None for value in invocation['env'].values())


def test_compose_rejects_old_provider(tmp_path, monkeypatch, mocked_tools):
    profile = tmp_path / 'profile.env'
    profile.write_text('ASTRA_API_KEY=example\n')
    monkeypatch.setenv('ASTRA_PODMAN_ENV_FILE', str(profile))
    monkeypatch.setenv('PODMAN_TEST_VERSION', '1.0.6')
    result = subprocess.run([str(ROOT / 'podman/compose.sh'), 'production'],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert '1.6.0 is required' in result.stderr
    assert len(calls(mocked_tools)) == 1


def test_build_push_uses_only_podman_and_resolves_paths(tmp_path, mocked_tools):
    script = ROOT / 'podman/images/build_push.sh'
    subprocess.run([str(script), 'test-tag', 'example/astra'], cwd=tmp_path,
                   check=True, capture_output=True, text=True)
    recorded = calls(mocked_tools)
    assert [call['args'][0] for call in recorded] == ['build', 'tag', 'push']
    assert all(call['tool'] == 'podman' for call in recorded)
    assert '--arch' in recorded[0]['args'] and 'amd64' in recorded[0]['args']
    assert '--pull' in recorded[0]['args']
    assert str(ROOT / 'podman/images/astra-web.Containerfile') in recorded[0]['args']
    assert recorded[-1]['args'][-1] == 'docker.io/example/astra:test-tag'


def test_failed_build_never_pushes(tmp_path, monkeypatch, mocked_tools):
    monkeypatch.setenv('PODMAN_TEST_FAIL_BUILD', '1')
    result = subprocess.run([str(ROOT / 'podman/images/build_push.sh'), 'test-tag'],
                            capture_output=True, text=True)
    assert result.returncode == 7
    assert [call['args'][0] for call in calls(mocked_tools)] == ['build']


def test_compose_rejects_old_engine_before_deployment(tmp_path, monkeypatch, mocked_tools):
    profile = tmp_path / 'profile.env'
    profile.write_text('ASTRA_API_KEY=example\n')
    monkeypatch.setenv('ASTRA_PODMAN_ENV_FILE', str(profile))
    monkeypatch.setenv('PODMAN_TEST_ENGINE_VERSION', '3.4.4')
    result = subprocess.run([str(ROOT / 'podman/compose.sh'), 'production', 'up', '-d'],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Podman >= 4.9 is required' in result.stderr
    assert all('up' not in call['args'] for call in calls(mocked_tools))


def test_development_envload_selects_local_podman_after_remote_profile(tmp_path, monkeypatch):
    profiles = tmp_path / 'env_profiles'
    profiles.mkdir()
    (tmp_path / 'podman').mkdir()
    profile = profiles / 'podman-development.env'
    profile.write_text((ROOT / 'env_profiles/podman-development.env').read_text())
    (tmp_path / 'podman/development.env').write_text((ROOT / 'podman/development.env.example').read_text())
    monkeypatch.setenv('CONTAINER_HOST', 'ssh://old-host')
    monkeypatch.setenv('CONTAINER_CONNECTION', 'old-connection')
    monkeypatch.setenv('DOCKER_HOST', 'ssh://docker-host')
    monkeypatch.setenv('DOCKER_CONTEXT', 'black')
    monkeypatch.setenv('COMPOSE_FILE', 'docker/docker-compose.yml')
    monkeypatch.setenv('COMPOSE_PROJECT_NAME', 'astra')
    keys = ['CONTAINER_HOST', 'CONTAINER_CONNECTION', 'DOCKER_HOST', 'DOCKER_CONTEXT',
            'COMPOSE_FILE', 'COMPOSE_PROJECT_NAME', 'PODMAN_COMPOSE_PROVIDER', 'ASTRA_ENV_PROFILE']
    inspect = f'import json, os; print(json.dumps({{key: os.getenv(key) for key in {keys!r}}}))'
    result = subprocess.run(
        ['bash', '-c', 'set -a\nsource "$1"\nset +a\nexec "$2" -c "$3"',
         'bash', str(profile), sys.executable, inspect],
        cwd=tmp_path.parent, check=True, capture_output=True, text=True,
    )
    values = json.loads(result.stdout)
    assert values['CONTAINER_HOST'] is None
    assert values['CONTAINER_CONNECTION'] is None
    assert values['DOCKER_HOST'] == values['DOCKER_CONTEXT'] == ''
    assert values['COMPOSE_FILE'].split(':') == ['podman/podman-compose.yml',
                                               'podman/podman-compose.development.yml']
    assert values['COMPOSE_PROJECT_NAME'] == 'astra-podman-development'
    assert values['ASTRA_ENV_PROFILE'] == 'podman-development'
    assert values['PODMAN_COMPOSE_PROVIDER'] == 'podman-compose'
