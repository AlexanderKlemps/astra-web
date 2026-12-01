from .tables import ApertureTable, FieldTable
from typing import Any, Literal, Self
from math import isfinite
from pydantic import (AliasChoices, Field, ConfigDict, FiniteFloat, computed_field,
                      field_validator, model_serializer, model_validator)
from astra_web.decorators.decorators import ini_exportable
from astra_web.schemas import RequestModel


class Module(RequestModel):
    @model_serializer
    def ser_model(self) -> dict[str, Any]:
        out_dict = dict()
        for key, val in self:
            if not type(self).model_fields[key].exclude == True and val is not None:
                out_dict[f'{key}({self.id})'] = val

        return out_dict


@ini_exportable
class Cavity(Module):
    id: int | None = Field(
        exclude=True,
        default=None,
        description="The ID of the cavity.")

    field_table: FieldTable = Field(
        exclude=True,
        description="Table containing lists of longitudinal positions z and corresponding \
                    field amplitudes v in free units.",
        json_schema_extra={'format': 'Unit: [m]'}
    )

    @computed_field(return_type=str)
    @property
    def File_Efield(self) -> str:
        prefix = "TWS_" if self.field_table.traveling_wave is not None else ""
        return f"{prefix}C{self.id}_E.dat"

    Nue: float = Field(
        default=1.3E0,
        validation_alias='frequency',
        description='Frequency of the RF field.',
        json_schema_extra={'format': 'Unit: [GHz]'}
    )
    C_pos: float = Field(
        default=0.0E0,
        validation_alias=AliasChoices('z_offset', 'z_0'),
        description='Longitudinal shift added to the positions in the cavity field table.',
        json_schema_extra={'format': 'Unit: [m]'}
    )
    C_smooth: int = Field(
        default=10,
        validation_alias='smoothing_iterations',
        description='Number of iterations for smoothing of transverse field components.'
    )
    C_higher_order: bool = Field(
        default=True,
        validation_alias='higher_order',
        description='If true, field expansion extends to 3rd order, 1st order if false.'
    )
    Phi: float = Field(
        default=0.0E0,
        validation_alias='phase',
        description='Initial phase of the RF field.',
        json_schema_extra={'format': 'Unit: [deg]'}
    )
    MaxE: float = Field(
        default=130.0E0,
        validation_alias='max_field_strength',
        title='Peak on-axis electric field [MV/m]',
        description='Peak on-axis longitudinal electric-field amplitude in MV/m (ASTRA MaxE).',
        json_schema_extra={'format': 'Unit: [MV/m]'}
    )

    C_numb: int | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices('cell_count', 'phase_advance'),
        description='Number of traveling-wave cells, excluding input and output coupler cells. '
                    'For traveling-wave field tables, omitted or null values use 120 cells '
                    '(the reference setup); override this for other cavity lengths. '
                    'cell_count * n / m must be an integer. '
                    'For ordinary field tables, omitted or null values are not exported.'
    )

    @model_validator(mode='after')
    def validate_cell_count(self) -> Self:
        header = self.field_table.traveling_wave
        if header is not None:
            if self.C_numb is None:
                self.C_numb = 120
            if (self.C_numb * header.n) % header.m != 0:
                raise ValueError('cell_count * traveling_wave.n / traveling_wave.m must be an integer')
        return self

    def write_to_disk(self, path) -> None:
        self.field_table.to_csv(f"{path}/{self.File_Efield}")

    @property
    def z_0(self):
        return self.C_pos

    def ser_model(self) -> dict[str, Any]:
        out_dict = super().ser_model()
        out_dict[f'File_Efield({self.id})'] = self.File_Efield

        return out_dict


@ini_exportable
class Solenoid(Module):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: int | None = Field(
        default=None,
        exclude=True,
        description="The ID of the solenoid."
    )
    field_table: FieldTable = Field(
        exclude=True,
        description="Table containing lists of longitudinal positions z and corresponding \
                    field amplitudes v in free units.",
        json_schema_extra={'format': 'Unit: [m]'}
    )

    @model_validator(mode='after')
    def validate_field_table(self):
        if self.field_table.traveling_wave is not None:
            raise ValueError('Traveling-wave field tables are supported for cavities, not solenoids')
        return self

    @computed_field(return_type=str)
    @property
    def File_Bfield(self) -> str:
        return f"S{self.id}_B.dat"

    S_pos: float | None = Field(
        default=None,
        validation_alias=AliasChoices('z_offset', 'z_0'),
        description='Longitudinal shift added to the solenoid field-table positions; null uses the ASTRA default.',
        json_schema_extra={'format': 'Unit: [m]'},
    )
    S_smooth: int = Field(
        default=10,
        validation_alias='smoothing_iterations',
        description='Number of iterations for smoothing of transverse field components.'
    )
    MaxB: float | None = Field(
        default=None,
        validation_alias='max_field_strength',
        description='Maximum on-axis longitudinal amplitude of the magnetic field.',
        json_schema_extra={'format': 'Unit: [T]'}
    )

    @property
    def z_0(self):
        return self.S_pos

    def ser_model(self) -> dict[str, Any]:
        out_dict = super().ser_model()
        out_dict[f'File_Bfield({self.id})'] = self.File_Bfield

        return out_dict

    def write_to_disk(self, path) -> None:
        self.field_table.to_csv(f"{path}/{self.File_Bfield}")


@ini_exportable
class Quadrupole(Module):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: int | None = Field(
        default=None,
        exclude=True,
        description="The ID of the quadrupole."
    )
    Q_length: float = Field(
        gt=0,
        validation_alias=AliasChoices('effective_length', 'q_len'),
        description='Effective Length of the Quadrupole.',
        json_schema_extra={'format': 'Unit: [m]'},
    )
    Q_K: float = Field(
        default=10,
        validation_alias=AliasChoices('focusing_strength', 'q_focus'),
        description='Focusing strength of the quadrupole.',
        json_schema_extra = {'format': 'Unit: [m^-2]'}
    )
    Q_Bore: float = Field(
        default=0.035,
        validation_alias=AliasChoices('fringe_taper_length', 'bore_radius'),
        description='Taper parameter for quadrupole field edge.',
        json_schema_extra={'format': 'Unit: [m]'}
    )
    Q_pos: float = Field(
        validation_alias=AliasChoices('z_center', 'z_0'),
        description='Longitudinal position of the quadrupole centre.',
        json_schema_extra={'format': 'Unit: [m]'}
    )

    @property
    def z_0(self):
        return self.Q_pos


class Dipole(Module):
    """ASTRA analytical dipole, also usable as a finite-length steering corrector."""

    id: int | None = Field(default=None, gt=0, exclude=True)
    D_Type: Literal['horizontal', 'vertical'] = Field(
        default='horizontal', validation_alias='type',
        description='Bending plane: horizontal (x-z) or vertical (y-z).'
    )
    length: FiniteFloat | None = Field(
        default=None, gt=0, exclude=True,
        description='Rectangular geometry: longitudinal distance between entrance and exit faces [m]. '
                    'Requires center; cannot be combined with explicit corner points.'
    )
    center: tuple[FiniteFloat, FiniteFloat] | None = Field(
        default=None, exclude=True,
        description='Rectangular geometry: [transverse, z] center [m], before offsets and rotations. '
                    'Transverse means x for horizontal bending and y for vertical bending.'
    )
    half_width: FiniteFloat | None = Field(
        default=None, gt=0, exclude=True,
        description='Rectangular transverse field-region half-width [m]. Omitted/null uses 1.0 m '
                    '(API convenience default). This bounds field calculation, not a physical aperture.'
    )
    D1: tuple[FiniteFloat, FiniteFloat] | None = Field(
        default=None,
        validation_alias='entrance_point_1',
        description='First entrance-edge point [transverse, z] in metres (ASTRA D1).'
    )
    D2: tuple[FiniteFloat, FiniteFloat] | None = Field(
        default=None,
        validation_alias='entrance_point_2',
        description='Second entrance-edge point [transverse, z] in metres (ASTRA D2).'
    )
    D3: tuple[FiniteFloat, FiniteFloat] | None = Field(
        default=None,
        validation_alias='exit_point_1',
        description='First exit-edge point [transverse, z] in metres (ASTRA D3); connects to D1.'
    )
    D4: tuple[FiniteFloat, FiniteFloat] | None = Field(
        default=None,
        validation_alias='exit_point_2',
        description='Second exit-edge point [transverse, z] in metres (ASTRA D4); connects to D2.'
    )
    D_Gap: tuple[FiniteFloat, FiniteFloat] | None = Field(
        default=None, validation_alias='fringe_taper_lengths',
        description='Positive entrance/exit fringe taper parameters [m], not full field extents. '
                    'Omitted or null uses ASTRA defaults (0.05 m each).'
    )
    D_strength: FiniteFloat | None = Field(
        default=None, validation_alias='field_strength',
        description='Signed dipole field [T]; omitted or null uses ASTRA default 0.0.'
    )
    D_radius: FiniteFloat | None = Field(
        default=None, validation_alias='bending_radius',
        description='Signed bending radius [m]. Nonzero values override field_strength; '
                    'ASTRA derives the field from the reference-particle energy. '
                    'Zero, omitted or null uses field_strength.'
    )
    D_xoff: FiniteFloat | None = Field(default=None, validation_alias='x_offset', description='Horizontal offset [m]; ASTRA default 0.')
    D_yoff: FiniteFloat | None = Field(default=None, validation_alias='y_offset', description='Vertical offset [m]; ASTRA default 0.')
    D_zoff: FiniteFloat | None = Field(default=None, validation_alias='z_offset', description='Longitudinal offset [m]; ASTRA default 0.')
    D_xrot: FiniteFloat | None = Field(default=None, validation_alias='xz_rotation', description='Rotation in x-z plane [rad], about the four-point average; ASTRA default 0.')
    D_yrot: FiniteFloat | None = Field(default=None, validation_alias='yz_rotation', description='Rotation in y-z plane [rad], about the four-point average; ASTRA default 0.')
    D_zrot: FiniteFloat | None = Field(default=None, validation_alias='xy_rotation', description='Rotation in x-y plane [rad], about the four-point average; ASTRA default 0.')

    @field_validator('D_Type', mode='before')
    @classmethod
    def normalize_type(cls, value):
        return value.lower() if isinstance(value, str) else value

    @model_validator(mode='after')
    def validate_geometry(self) -> Self:
        explicit = (self.D1, self.D2, self.D3, self.D4)
        rectangular = any(value is not None for value in (self.length, self.center, self.half_width))
        if rectangular:
            if any(point is not None for point in explicit):
                raise ValueError('Use length/center or explicit corner points, not both')
            if self.length is None or self.center is None:
                raise ValueError('Rectangular dipoles require both length and center')
        elif any(point is None for point in explicit):
            raise ValueError('Provide all four corner points or both length and center')
        d1, d2, d3, d4 = self.corner_points
        if not all(isfinite(value) for point in (d1, d2, d3, d4) for value in point):
            raise ValueError('Derived dipole corner coordinates must be finite')
        # Boundary order is D1 -> D2 -> D4 -> D3, not numerical order.
        points = [d1, d2, d4, d3]
        turns = []
        for index in range(4):
            a, b, c = (points[(index + offset) % 4] for offset in range(3))
            turns.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
        if not (all(turn > 0 for turn in turns) or all(turn < 0 for turn in turns)):
            raise ValueError('Dipole points must form a nondegenerate convex boundary in D1, D2, D4, D3 order')
        if self.D_Gap is not None and any(gap <= 0 for gap in self.D_Gap):
            raise ValueError('fringe_taper_lengths must both be positive')
        return self

    @property
    def corner_points(self) -> tuple:
        if self.length is None or self.center is None:
            return self.D1, self.D2, self.D3, self.D4
        transverse, z = self.center
        width = self.half_width if self.half_width is not None else 1.0
        entrance, exit = z - self.length / 2, z + self.length / 2
        return ((transverse + width, entrance), (transverse - width, entrance),
                (transverse + width, exit), (transverse - width, exit))

    @property
    def z_0(self) -> float:
        # Used only for deterministic input ordering; ASTRA applies rotations.
        return min(point[1] for point in self.corner_points) + (self.D_zoff or 0.0)

    def ser_model(self) -> dict[str, Any]:
        values = super().ser_model()
        for name, point in zip(('D1', 'D2', 'D3', 'D4'), self.corner_points):
            values[f'{name}({self.id})'] = point
        values.pop(f'D_Gap({self.id})', None)
        if self.D_Gap is not None:
            for edge, gap in enumerate(self.D_Gap, start=1):
                values[f'D_Gap({edge},{self.id})'] = gap
        return values

    def to_ini(self) -> str:
        lines = []
        for key, value in self.ser_model().items():
            if isinstance(value, tuple):
                encoded = f'({value[0]}, {value[1]})'
            elif isinstance(value, str):
                encoded = f"'{value}'"
            else:
                encoded = str(value)
            lines.append(f'    {key} = {encoded}\n')
        return ''.join(lines)


class Aperture(Module):
    """An aperture contour or one of ASTRA's built-in aperture geometries."""

    model_config = ConfigDict(extra='forbid')

    id: int | None = Field(default=None, exclude=True)
    aperture_type: Literal['table', 'RAD', 'Cir', 'Scr_X', 'Scr_Y', 'Col_X', 'Col_Y'] = Field(
        default='table', validation_alias='type', exclude=True,
        description='Use table for a contour, or an ASTRA keyword for a built-in geometry.'
    )
    aperture_table: ApertureTable | None = Field(default=None, exclude=True)
    Ap_Z1: FiniteFloat | None = Field(
        default=None, validation_alias='z_start', description='Local start position in metres; keyword geometries only.'
    )
    Ap_Z2: FiniteFloat | None = Field(
        default=None, validation_alias='z_end', description='Local end position in metres; keyword geometries only.'
    )
    Ap_R: FiniteFloat | None = Field(
        default=None, validation_alias='radius',
        description='Millimetres: signed radius for RAD (negative means plug), signed scraper distance, or collimator half gap.'
    )
    grid_radii: list[FiniteFloat] | None = Field(
        default=None, exclude=True, min_length=2, max_length=40,
        description='Cir only: alternating inner and outer radii of up to 20 grid rings, in millimetres.'
    )
    A_pos: FiniteFloat = Field(
        default=0.0, validation_alias='z_offset', description='Longitudinal shift in metres, added to local geometry positions.'
    )
    A_xoff: FiniteFloat = Field(default=0.0, validation_alias='x_offset', description='Horizontal offset in metres.')
    A_yoff: FiniteFloat = Field(default=0.0, validation_alias='y_offset', description='Vertical offset in metres.')
    A_xrot: FiniteFloat = Field(default=0.0, validation_alias='xz_rotation', description='Rotation in the x-z plane, in radians.')
    A_yrot: FiniteFloat = Field(default=0.0, validation_alias='yz_rotation', description='Rotation in the y-z plane, in radians.')
    A_zrot: FiniteFloat = Field(default=0.0, validation_alias='xy_rotation', description='Rotation in the x-y plane, in radians.')

    @field_validator('aperture_type', mode='before')
    @classmethod
    def normalize_type(cls, value):
        if isinstance(value, str):
            keywords = {name.lower(): name for name in ('table', 'RAD', 'Cir', 'Scr_X', 'Scr_Y', 'Col_X', 'Col_Y')}
            return keywords.get(value.lower(), value)
        return value

    @model_validator(mode='after')
    def validate_geometry(self) -> Self:
        if self.aperture_type == 'table':
            if self.aperture_table is None:
                raise ValueError('A table aperture requires aperture_table')
            if any(value is not None for value in (self.Ap_Z1, self.Ap_Z2, self.Ap_R, self.grid_radii)):
                raise ValueError('Table apertures cannot also specify z_start, z_end, radius, or grid_radii')
        else:
            if self.aperture_table is not None:
                raise ValueError('Keyword apertures cannot also specify aperture_table')
            if self.Ap_Z1 is None or self.Ap_Z2 is None or self.Ap_Z1 >= self.Ap_Z2:
                raise ValueError('Keyword apertures require z_start < z_end')
            if self.aperture_type == 'Cir':
                if self.Ap_R is not None:
                    raise ValueError('Cir apertures use grid_radii, not radius')
                radii = self.grid_radii
                if radii is None or len(radii) % 2:
                    raise ValueError('Cir requires pairs of inner and outer grid_radii')
                if any(radius < 0 for radius in radii):
                    raise ValueError('Grid radii must be nonnegative')
                if any(outer <= inner for inner, outer in zip(radii[::2], radii[1::2])):
                    raise ValueError('Each grid ring requires inner radius < outer radius')
                if any(right < left for left, right in zip(radii, radii[1:])):
                    raise ValueError('Grid rings must be ordered and cannot overlap')
            else:
                if self.grid_radii is not None:
                    raise ValueError('Only Cir apertures accept grid_radii')
                if self.Ap_R is None:
                    raise ValueError('This aperture type requires radius')
                if self.aperture_type in ('Col_X', 'Col_Y') and self.Ap_R <= 0:
                    raise ValueError('Collimator radius (half gap) must be positive')
        return self

    @computed_field(return_type=str)
    @property
    def File_Aperture(self) -> str:
        return f'A{self.id}.dat' if self.aperture_type == 'table' else self.aperture_type

    @property
    def z_0(self) -> float:
        local_start = self.aperture_table.z[0] if self.aperture_table is not None else self.Ap_Z1
        return self.A_pos + local_start

    def ser_model(self) -> dict[str, Any]:
        out_dict = super().ser_model()
        out_dict[f'File_Aperture({self.id})'] = self.File_Aperture
        if self.grid_radii is not None:
            for index, radius in enumerate(self.grid_radii, start=1):
                out_dict[f'Ap_GR({self.id},{index})'] = radius
        return out_dict

    def to_ini(self) -> str:
        # The shared JSON-based formatter removes commas, including Ap_GR(i,j).
        lines = []
        for key, value in self.ser_model().items():
            encoded = f"'{value}'" if isinstance(value, str) else str(value)
            lines.append(f'    {key} = {encoded}\n')
        return ''.join(lines)

    def write_to_disk(self, path) -> None:
        if self.aperture_table is not None:
            self.aperture_table.to_csv(f'{path}/{self.File_Aperture}')
