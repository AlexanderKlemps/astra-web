import asyncio
import json
from pathlib import Path
from subprocess import CompletedProcess

import pandas as pd
import pytest
from fastapi import Depends
from pydantic import ValidationError

from astra_web import main, utils
from astra_web.auth import auth_schemes
from astra_web.simulation import simulation
from astra_web.simulation.schemas import io


@pytest.fixture
def storage(tmp_path, monkeypatch):
    for module in (io, simulation, utils, main):
        monkeypatch.setattr(module, 'SIMULATION_DATA_PATH', str(tmp_path))
    monkeypatch.setattr(auth_schemes, 'API_KEYS', ['screen-test-key'])

    async def authenticate(api_key: str = Depends(auth_schemes.auth_scheme)):
        return auth_schemes.api_key_auth(api_key)

    monkeypatch.setitem(main.app.dependency_overrides, auth_schemes.api_key_auth, authenticate)
    return tmp_path


def snapshot(z, momentum=1000000):
    return f'0 0 {z} 0 0 {momentum} 0 -0.001 1 5\n0.001 0 0 0 0 10 0 -0.001 1 5\n'


def test_screens_sorted_deduplicated_and_exported_without_mutating_input():
    payload = [2.5, 1.25, 2.5, 0, 3]
    specs = io.SimulationOutputSpecification(z_stop=3, screen_positions=payload)
    assert payload == [2.5, 1.25, 2.5, 0, 3]
    assert specs.screen_positions == [0., 1.25, 2.5, 3.]
    ini = specs.to_ini()
    assert 'screen_positions' not in ini
    assert 'Screen(1) = 0.0' in ini
    assert 'Screen(2) = 1.25' in ini
    assert 'Screen(3) = 2.5' in ini
    assert 'Screen(4) = 3.0' in ini
    assert 'Screen(5)' not in ini


@pytest.mark.parametrize('positions', [None, []])
def test_no_screens_is_backward_compatible(positions):
    specs = io.SimulationOutputSpecification(screen_positions=positions)
    assert specs.screen_positions == []
    assert 'Screen(' not in specs.to_ini()
    assert io.SimulationOutputSpecification().to_ini() == specs.to_ini()


@pytest.mark.parametrize('positions', [[float('nan')], [float('inf')], [-.1], [2], ['bad'], 1])
def test_invalid_screens_are_rejected(positions):
    with pytest.raises(ValidationError) as error:
        io.SimulationOutputSpecification(screen_positions=positions)
    assert error.value.errors()[0]['loc'][0] == 'screen_positions'


def test_screens_require_particle_output_and_support_negative_coordinates():
    with pytest.raises(ValidationError, match='generate_complete_particle_output=true'):
        io.SimulationOutputSpecification(screen_positions=[.5], generate_complete_particle_output=False)
    specs = io.SimulationOutputSpecification(z_start=-2, z_stop=0, screen_positions=[-.5, -1.5])
    assert specs.screen_positions == [-1.5, -.5]


def test_screens_respect_astra_array_capacity():
    with pytest.raises(ValidationError, match='500'):
        io.SimulationOutputSpecification(screen_positions=[index / 1000 for index in range(501)])


def get_simulation(sim_id):
    messages = []
    path = f'/simulations/{sim_id}'

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message):
        messages.append(message)

    async def request():
        await asyncio.wait_for(main.app({
            'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
            'method': 'GET', 'scheme': 'http', 'path': path, 'raw_path': path.encode(),
            'root_path': '', 'query_string': b'', 'headers': [(b'x-api-key', b'screen-test-key')],
            'client': ('127.0.0.1', 12345), 'server': ('testserver', 80),
        }, receive, send), timeout=5)

    asyncio.run(request())
    status = next(message['status'] for message in messages if message['type'] == 'http.response.start')
    body = json.loads(b''.join(message.get('body', b'') for message in messages
                               if message['type'] == 'http.response.body'))
    return status, body


@pytest.mark.parametrize('run_number', [1, 7])
def test_screen_distributions_survive_packing_and_http_get(storage, monkeypatch, run_number):
    request = io.SimulationInput(
        run_specs={'sim_id': 'screens', 'run_number': run_number},
        output_specs={'z_stop': 3, 'screen_positions': [2.5, 1.25]},
    )
    suffix = f'{run_number:03}'

    def execute(*args, **kwargs):
        directory = Path(kwargs['cwd'])
        # Deliberately use identifiers unrelated to centimetres. ASTRA changes
        # filename units and origins when required; the Log supplies positions.
        for identifier, z, momentum in [(0, 0, 100), (12, 1.25, 200), (25, 2.5, 300), (30, 3, 400)]:
            (directory / f'run.{identifier:04}.{suffix}').write_text(snapshot(z, momentum))
        (directory / f'run.Log.{suffix}').write_text(
            "&OUTPUT\n Screen=1.25, 2.5\n/\n"
            f"{'run.0012.' + suffix:50}  1.2500D+00  0.0000D+00\n"
            f"{'run.0025.' + suffix:50}  2.5000D+00  0.0000D+00\n"
        )
        return CompletedProcess(args[0], 0, b'finished', b'')

    monkeypatch.setattr(simulation, 'run', execute)
    main._run_simulation(request)
    archive = storage / 'screens' / 'snapshots.parquet'
    assert archive.exists()
    assert len(pd.read_parquet(archive)) == 8
    assert not list(archive.parent.glob(f'run.[0-9]*.{suffix}'))
    status, body = get_simulation('screens')
    assert status == 200, body
    assert len(body['particles']) == 4
    assert [screen['position'] for screen in body['screens']] == [1.25, 2.5]
    assert [screen['actual_position'] for screen in body['screens']] == [1.25, 2.5]
    assert [screen['particles']['pz'][0] for screen in body['screens']] == [200., 300.]
    assert body['screens'][0]['particles']['x'] == [0., .001]


def test_log_positions_take_precedence_over_reference_particle_position(storage):
    request = io.SimulationInput(output_specs={'screen_positions': [.5]})
    request.write_to_disk()
    directory = Path(request.run_dir)
    (directory / 'run.out').write_text('finished')
    # A reference particle need not be at the bunch centre.
    (directory / 'run.0099.001').write_text(snapshot(.49))
    (directory / 'run.Log.001').write_text('run.0099.001 5.0000D-01 0.0000D+00\n')
    response = main.download_simulation_results(request.sim_id)
    assert response.screens[0].actual_position == .5
    assert response.screens[0].particles.z == [.49, 0.]
    assert (directory / 'run.0099.001').exists()


def test_screens_without_log_fall_back_to_full_bunch_centre(storage):
    request = io.SimulationInput(output_specs={'screen_positions': [.5]})
    request.write_to_disk()
    directory = Path(request.run_dir)
    (directory / 'run.out').write_text('finished')
    (directory / 'run.0050.001').write_text(
        '0 0 .49 0 0 1000000 0 -.001 1 5\n'
        '0 0 .02 0 0 10 0 -.001 1 5\n'
        '0 0 10 0 0 0 0 -.001 1 -1\n'
    )
    response = main.download_simulation_results(request.sim_id)
    assert response.screens[0].actual_position == .5
    assert len(response.screens[0].particles.x) == 3


@pytest.mark.parametrize('produced', [False, True])
def test_missing_screens_are_explicit_and_do_not_use_neighbouring_snapshots(storage, produced):
    request = io.SimulationInput(output_specs={'screen_positions': [.25, .5]})
    request.write_to_disk()
    directory = Path(request.run_dir)
    (directory / 'run.out').write_text('stopped')
    if produced:
        (directory / 'run.0025.001').write_text(snapshot(.25))
    response = main.download_simulation_results(request.sim_id)
    assert (response.screens[0].particles is not None) == produced
    assert response.screens[1].particles is None
    assert response.screens[1].actual_position is None


def test_post_returns_screens_too(storage, monkeypatch):
    request = io.SimulationInput(output_specs={'screen_positions': [.5]})

    def execute(*args, **kwargs):
        (Path(kwargs['cwd']) / 'run.0050.001').write_text(snapshot(.5))
        return CompletedProcess(args[0], 0, b'finished', b'')

    monkeypatch.setattr(simulation, 'run', execute)
    response = main._run_simulation_and_return_results(request)
    assert response.screens[0].position == .5
    assert len(response.screens[0].particles.x) == 2


def test_legacy_no_screens_get_and_openapi(storage):
    request = io.SimulationInput()
    request.write_to_disk()
    (Path(request.run_dir) / 'run.out').write_text('finished')
    assert main.download_simulation_results(request.sim_id).screens == []
    schema = main.app.openapi()
    output_specs = schema['components']['schemas']['SimulationOutputSpecification']['properties']
    assert 'screen_positions' in output_specs
    assert 'screens' in schema['components']['schemas']['SimulationOutput']['properties']
