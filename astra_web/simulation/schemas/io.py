import os
import json
import numpy as np
from datetime import datetime
from shortuuid import uuid
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict, FiniteFloat, field_validator
from fastapi import HTTPException
from astra_web.decorators.decorators import ini_exportable
from astra_web.schemas import RequestModel
from astra_web.utils import SIMULATION_DATA_PATH
from astra_web.generator.schemas.particles import Particles
from .run import SimulationRunSpecifications
from .modules import Aperture, Solenoid, Cavity, Quadrupole, Dipole
from .space_charge import SpaceCharge
from .tables import XYEmittanceTable, ZEmittanceTable

@ini_exportable
class SimulationOutputSpecification(RequestModel):
    model_config = ConfigDict(extra='forbid')

    ZSTART: float = Field(
        default=0.0,
        validation_alias='z_start',
        description='Minimal z position for the generation of output.',
        json_schema_extra={'format': 'Unit: [m]'},
    )
    ZSTOP: float = Field(
        default=1.0,
        validation_alias='z_stop',
        description='Longitudinal stop position. Tracking will stop when the bunch center passes z_stop.',
        json_schema_extra={'format': 'Unit: [m]'},
    )
    Zemit: int = Field(
        default=100,
        validation_alias='emittance_checkpoint_num',
        description='The interval z_stop - z_start is divided into z_emit sub-intervals. At the end of \
                     each sub-interval statistical bunch parameters such as emittance are saved. It is advised to set \
                     a multiple of z_phase as value.',
        gt=0
    )
    Zphase: int = Field(
        default=1,
        validation_alias='distribution_checkpoint_num',
        gt=0,
        description='The interval z_stop - z_start is divided into z_emit sub-intervals. At the end of \
                     each sub-interval a complete particle distribution is saved.'
    )
    High_res: bool = Field(
        default=True,
        validation_alias='high_accuracy',
        description='If true, particle distributions are saved with increased accuracy'
    )
    RefS: bool = Field(
        default=True,
        validation_alias='generate_reference_output',
        description='If true, ASTRA generates output of the off-axis reference trajectory, energy gain etc. at each \
                     Runge-Kutta time step.'
    )
    EmitS: bool = Field(
        default=True,
        validation_alias='generate_emittance_output',
        description='If true, output of the beam emittance and other statistical beam parameters is generated. The parameters \
                    are calculated and stored at the end of each sub-interval defined by z_emit.'
    )
    Tr_emitS: bool = Field(
        default=True,
        validation_alias='generate_ts_emittance_output',
        description='If true, output of the trace space beam emittance and other statistical beam parameters is \
                    generated. The parameters are calculated and stored at the end of each sub-interval defined by z_emit.'
    )
    PhaseS: bool = Field(
        default=True,
        validation_alias='generate_complete_particle_output',
        description='If true, the complete particle distribution is saved at z_phase different locations.'
    )
    screen_positions: list[FiniteFloat] | None = Field(
        default_factory=list,
        max_length=500,
        description='Additional longitudinal output positions in metres (ASTRA Screen). '
                    'Sorted in increasing order; duplicate positions are removed. '
                    'Positions must lie between z_start and z_stop and require '
                    'generate_complete_particle_output=true. At most 500 positions. '
                    'Null means no screens.',
        json_schema_extra={'format': 'Unit: [m]'},
    )

    @field_validator('screen_positions', mode='before')
    @classmethod
    def normalize_no_screens(cls, value):
        return [] if value is None else value

    @field_validator('screen_positions')
    @classmethod
    def validate_screens(cls, value, info):
        positions = sorted(set(value))
        if positions and not info.data.get('PhaseS', True):
            raise ValueError('screen_positions requires generate_complete_particle_output=true')
        start, stop = info.data.get('ZSTART'), info.data.get('ZSTOP')
        if start is not None and stop is not None and any(not start <= z <= stop for z in positions):
            raise ValueError('screen_positions must lie between z_start and z_stop')
        return positions

    def to_ini(self) -> str:
        settings = self._to_ini(exclude={'screen_positions'})
        screens = ''.join(f'    Screen({index}) = {position}\n'
                          for index, position in enumerate(self.screen_positions, start=1))
        return "&OUTPUT" + settings + screens + "/"


@ini_exportable
class SimulationInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    _sim_id: str | None = None

    @property
    def sim_id(self):
        return self._sim_id

    @property
    def run_dir(self):
        return f"{SIMULATION_DATA_PATH}/{self.sim_id}"

    run_specs: SimulationRunSpecifications = Field(
        default=SimulationRunSpecifications(),
        description='Specifications of operative run parameters such as thread numbers, run directories and more.'
    )
    output_specs: SimulationOutputSpecification = Field(
        default=SimulationOutputSpecification(),
        description='Specifications about the output files generated by the simulation.'
    )
    cavities: list[Cavity] = Field(
        default=[],
        description='Specifications of cavities existing in the simulation setup. If not specified differently, \
            cavities will be ordered by their z_offset values.',
    )
    solenoids: list[Solenoid] = Field(
        default=[],
        description='Specifications of solenoids existing in the simulation setup. If not specified differently, \
            solenoids will be ordered by z_offset when all offsets are specified.',
    )
    quadrupoles: list[Quadrupole] = Field(
        default=[],
        description='Specifications of quadrupoles existing in the simulation setup. If not specified differently, \
                quadrupoles will be ordered by their z_center values.',
    )
    dipoles: list[Dipole] = Field(
        default_factory=list,
        description='Analytical dipoles and finite-length correctors, ordered by minimum corner z plus z_offset.'
    )
    apertures: list[Aperture] = Field(
        default_factory=list,
        description='Aperture geometries, ordered by longitudinal start position including z_offset.'
    )
    space_charge: SpaceCharge = Field(
        default=SpaceCharge(),
        description=''
    )

    def sort_and_set_ids(self, attribute_key: str) -> None:
        attr = getattr(self, attribute_key)
        if not np.any(list(map(lambda o: o.z_0 is None, attr))):
            setattr(self, attribute_key, sorted(attr, key=lambda element: element.z_0))
        for idx, element in enumerate(getattr(self, attribute_key), start=1):
            element.id = idx

    def model_post_init(self, __context) -> None:
        self._sim_id = self.run_specs.sim_id or f"{datetime.now().strftime('%Y-%m-%d')}-{uuid()[:8]}"
        try:
            os.mkdir(self.run_dir)
        except FileExistsError:
            raise HTTPException(status_code=409, detail={
                "message": "Simulation ID already exists; choose a different sim_id.",
                "sim_id": self.sim_id,
            })
        any(self.sort_and_set_ids(s) for s in ['cavities', 'solenoids', 'quadrupoles', 'dipoles', 'apertures'])
        with open(f"{self.run_dir}/input.json", "w") as f:
            data = {
                "solenoid_strength": self.solenoids[0].MaxB if self.solenoids else None,
                "spot_size": self.run_specs.XYrms,
                "emission_time": self.run_specs.Trms,
                "global_rf_phase_shift": self.run_specs.global_rf_phase_shift,
                "gun_phase": self.cavities[0].Phi if self.cavities else None,
                "gun_gradient": self.cavities[0].MaxE if self.cavities else None,
                "input_distribution": self.run_specs.particle_file_name,
            }
            str_ = json.dumps(data,
                              indent=4, sort_keys=True,
                              separators=(',', ': '),
                              ensure_ascii=False)
            f.write(str_)

    def to_ini(self) -> str:
        has_cavities = str(len(self.cavities) > 0).lower()
        has_solenoids = str(len(self.solenoids) > 0).lower()
        has_quadrupoles = str(len(self.quadrupoles) > 0).lower()
        has_dipoles = str(bool(self.dipoles)).lower()
        has_apertures = str(bool(self.apertures)).lower()
        
        global_phase = self.run_specs.global_rf_phase_shift
        global_phase_line = "" if global_phase is None else f"    Phi(0) = {global_phase}\n"
        cavity_str = f"&CAVITY\n    LEfield = {has_cavities}\n{global_phase_line}{''.join([c.to_ini() for c in self.cavities])}/"
        solenoid_str = f"&SOLENOID\n    LBfield = {has_solenoids}\n{''.join([s.to_ini() for s in self.solenoids])}/"
        quadrupole_str = f"&QUADRUPOLE\n    LQUAD= {has_quadrupoles}\n{''.join([q.to_ini() for q in self.quadrupoles])}/"
        dipole_str = f"&DIPOLE\n    LDipole = {has_dipoles}\n{''.join(d.to_ini() for d in self.dipoles)}/"
        aperture_str = f"&APERTURE\n    LApert = {has_apertures}\n{''.join(a.to_ini() for a in self.apertures)}/"
        
        run_str = self.run_specs.to_ini()
        charge_str = self.space_charge.to_ini()
        output_str = self.output_specs.to_ini()

        return "\n\n".join([run_str, output_str, charge_str, cavity_str, solenoid_str, quadrupole_str, dipole_str, aperture_str]) + "\n"

    @property
    def input_filename(self) -> str:
        return f"{self.run_dir}/run.in"

    def write_to_disk(self) -> str:
        if not os.path.exists(self.run_dir): os.mkdir(self.run_dir)
        ini_string = self.to_ini()
        with open(self.input_filename, "w") as input_file:
            input_file.write(ini_string)
        for o in self.solenoids + self.cavities + self.apertures:
            o.write_to_disk(self.run_dir)

        return ini_string


class ScreenOutput(BaseModel):
    position: float = Field(description='Requested longitudinal screen position in metres.')
    actual_position: float | None = Field(
        default=None, description='Saved longitudinal bunch position in metres, when available.'
    )
    particles: Particles | None = Field(
        default=None,
        description='Full particle distribution in the same ASTRA format as particles; '
                    'null if ASTRA produced no distribution at this screen.',
    )


class SimulationOutput(BaseModel):
    sim_id: str
    input_ini: str
    run_output: str
    particles: Optional[list[Particles]] = Field(
        default=[Particles()]
    )
    screens: list[ScreenOutput] = Field(
        default_factory=list,
        description='Requested screens in increasing longitudinal order. '
                    'Empty when no screens were requested.',
    )
    emittance_x: Optional[XYEmittanceTable] = Field(
        default=None,
    )
    emittance_y: Optional[XYEmittanceTable] = Field(
        default=None,
    )
    emittance_z: Optional[ZEmittanceTable] = Field(
        default=None
    )


class StatisticsInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    sim_ids: list[str] = []
    n_slices: int = Field(
        default=20,
        description='Number of slices to be used for slice emittance calculation.'
    )


class StatisticsOutput(BaseModel):
    sim_id: str
    particle_counts: dict = Field(
        description='Number of particles - active, inactive, total.'
    )
    z_pos: float = Field(
        default=-1,
        description='Longitudinal position at which statistics were calculated.'
    )
    ptp_z: float = Field(
        default=-1,
        description='Bunch length in [mm].'
    )
    inputs: dict = Field(
        default={},
        description='Dictionary holding initial inputs to the simulation.'
    )
    slice_zs: list[float] = Field(
        default=[],
        description='Slice positions.'
    )
    slice_emittances: list[float] = Field(
        default=[],
        description="Slice emittances at slice positions."
    )
    slice_densities: list[float] = Field(
        default=[],
        description='Slice densities at slice positions.'
    )
    slice_mismatch: list[float] = Field(
        default=[],
        description='Slice twiss mismatch parameters at slice positions.'
    )
    slice_twiss: list = Field(
        default=[],
        description='Slice twiss parameters at in x-y planes.'
    )
    bunch_twiss: list[float] = Field(
        default=[],
        description='Bunch twiss parameters.'
    )
    macroscopic_states: list[list[float]] = Field(
        default=[],
        description="List of macroscopic bunch states at positions along the beamline within the simulation horizon."
    )
