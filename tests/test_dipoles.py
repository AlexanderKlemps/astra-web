import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from astra_web import main
from astra_web.simulation.schemas import io
from astra_web.simulation.schemas.modules import Dipole


# ASTRA manual section 6.13: [transverse coordinate, longitudinal coordinate], m.
GEOMETRY = {
    'entrance_point_1': [1.0, 0.6], 'entrance_point_2': [-1.0, 0.9],
    'exit_point_1': [1.0, 1.4], 'exit_point_2': [-1.3, 1.2],
}


def test_manual_geometry_exports_complex_coordinates_and_gap_indices():
    dipole = Dipole(id=3, **GEOMETRY, type='VERTICAL', field_strength=-0.02,
                    fringe_taper_lengths=[0.02, 0.03], z_offset=0.5, xy_rotation=0.1)
    ini = dipole.to_ini()
    assert "D_Type(3) = 'vertical'" in ini
    assert 'D1(3) = (1.0, 0.6)' in ini
    assert 'D2(3) = (-1.0, 0.9)' in ini
    assert 'D3(3) = (1.0, 1.4)' in ini
    assert 'D4(3) = (-1.3, 1.2)' in ini
    assert 'D_Gap(1,3) = 0.02' in ini
    assert 'D_Gap(2,3) = 0.03' in ini
    assert 'D_strength(3) = -0.02' in ini
    assert 'D_zoff(3) = 0.5' in ini
    assert 'D_zrot(3) = 0.1' in ini
    assert dipole.z_0 == pytest.approx(1.1)
    assert dipole.model_dump()['D_Gap(2,3)'] == .03


def test_defaults_and_nulls_do_not_export_unspecified_fields():
    dipole = Dipole(id=1, **GEOMETRY, field_strength=None, fringe_taper_lengths=None,
                    bending_radius=None, z_offset=None)
    ini = dipole.to_ini()
    assert "D_Type(1) = 'horizontal'" in ini
    for key in ('D_strength', 'D_radius', 'D_Gap', 'D_zoff'):
        assert key not in ini
    zero = Dipole(id=1, **GEOMETRY, field_strength=0, bending_radius=0, z_offset=0)
    assert 'D_strength(1) = 0.0' in zero.to_ini()
    assert 'D_radius(1) = 0.0' in zero.to_ini()


def test_astra_names_and_signed_radius_are_supported():
    dipole = Dipole(id=2, D1=[1, .6], D2=[-1, .9], D3=[1, 1.4], D4=[-1.3, 1.2],
                    D_Type='horizontal', D_strength=0.1, D_radius=-2)
    assert 'D_radius(2) = -2.0' in dipole.to_ini()
    assert 'D_strength(2) = 0.1' in dipole.to_ini()


@pytest.mark.parametrize('changes', [
    {'type': 'diagonal'}, {'type': None}, {'field_strength': float('nan')},
    {'bending_radius': float('inf')}, {'z_offset': float('-inf')},
    {'entrance_point_1': [1]}, {'entrance_point_1': [1, 2, 3]},
    {'entrance_point_1': [float('nan'), .6]},
    {'entrance_point_2': [1, .6]},  # collapsed entrance edge
    {'exit_point_1': [-1.3, 1.2], 'exit_point_2': [1, 1.4]},  # crossed sides
    {'exit_point_1': [0, .8]},  # nonconvex polygon
    {'fringe_taper_lengths': [0, .05]}, {'fringe_taper_lengths': [-.1, .05]},
    {'fringe_taper_lengths': [.1]}, {'fringe_taper_lengths': [.1, float('inf')]},
    {'field_strength': .1, 'D_strength': .2}, {'unexpected': 1},
])
def test_invalid_dipoles_are_rejected(changes):
    with pytest.raises(ValidationError):
        Dipole(**{**GEOMETRY, **changes})


def test_dipole_only_request_sorts_assigns_ids_and_writes_no_maps(tmp_path, monkeypatch):
    monkeypatch.setattr(io, 'SIMULATION_DATA_PATH', str(tmp_path))
    request = io.SimulationInput.model_validate_json(json.dumps({'dipoles': [
        {**GEOMETRY, 'field_strength': .001, 'z_offset': 2},
        {**GEOMETRY, 'type': 'vertical', 'field_strength': -.002},
    ]}))
    assert [d.id for d in request.dipoles] == [1, 2]
    assert [d.D_Type for d in request.dipoles] == ['vertical', 'horizontal']
    ini = request.write_to_disk()
    section = ini.split('&DIPOLE')[1].split('/')[0]
    assert 'LDipole = true' in section
    assert 'D_strength(1) = -0.002' in section
    assert 'D_strength(2) = 0.001' in section
    assert (Path(request.run_dir) / 'run.in').read_text() == ini
    assert sorted(p.name for p in Path(request.run_dir).iterdir()) == ['input.json', 'run.in']


def test_empty_dipoles_are_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(io, 'SIMULATION_DATA_PATH', str(tmp_path))
    assert '&DIPOLE\n    LDipole = false\n/' in io.SimulationInput().to_ini()


def test_bad_nested_dipole_does_not_create_run_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(io, 'SIMULATION_DATA_PATH', str(tmp_path))
    with pytest.raises(ValidationError):
        io.SimulationInput(dipoles=[{'field_strength': .1}])
    assert not list(tmp_path.iterdir())


def test_openapi_exposes_dipoles_on_both_simulation_requests():
    schema = main.app.openapi()
    assert 'dipoles' in schema['components']['schemas']['SimulationInput']['properties']
    model = schema['components']['schemas']['Dipole']['properties']
    assert 'entrance_point_1' in model and 'field_strength' in model
    for method in ('post', 'put'):
        request = schema['paths']['/simulations'][method]['requestBody']
        assert request['content']['application/json']['schema']['$ref'].endswith('/SimulationInput')


@pytest.mark.parametrize('plane', ['horizontal', 'vertical'])
def test_length_center_geometry_exports_equivalent_corners(plane):
    rectangle = Dipole(id=2, type=plane, length=.5, center=[.01, 2], half_width=.03,
                       field_strength=.001, z_offset=.1)
    explicit = Dipole(id=2, type=plane, D1=[.04, 1.75], D2=[-.02, 1.75],
                      D3=[.04, 2.25], D4=[-.02, 2.25], field_strength=.001, z_offset=.1)
    for actual, expected in zip(rectangle.corner_points, explicit.corner_points):
        assert actual == pytest.approx(expected)
    text = rectangle.to_ini()
    assert 'D1(2) = (0.04, 1.75)' in text
    assert 'D4(2)' in text
    assert rectangle.z_0 == pytest.approx(1.85)
    assert 'length(' not in text and 'center(' not in text and 'half_width(' not in text
    assert rectangle.D1 is None  # Convenience input is not mutated by export.


def test_rectangular_default_width_and_nested_revalidation(tmp_path, monkeypatch):
    monkeypatch.setattr(io, 'SIMULATION_DATA_PATH', str(tmp_path))
    magnet = Dipole(length=.2, center=[0, 1], half_width=None)
    assert magnet.corner_points[0] == pytest.approx((1, .9))
    request = io.SimulationInput(dipoles=[magnet])
    assert request.dipoles[0].center == (0, 1)
    assert 'D3(1) = (1.0, 1.1)' in request.write_to_disk()


@pytest.mark.parametrize('payload', [
    {'length': .1}, {'center': [0, 1]}, {'half_width': .01},
    {'length': 0, 'center': [0, 1]}, {'length': -.1, 'center': [0, 1]},
    {'length': .1, 'center': [0, 1], 'half_width': 0},
    {'length': .1, 'center': [0, float('nan')]},
    {'length': .1, 'center': [0, 1, 2]},
    {'length': float('inf'), 'center': [0, 1]},
    {**GEOMETRY, 'length': .1, 'center': [0, 1]},
    {**GEOMETRY, 'half_width': .01},
])
def test_invalid_rectangular_geometry_is_rejected(payload):
    with pytest.raises(ValidationError):
        Dipole(**payload)
