"""Associate ASTRA screen requests with saved particle distributions.

Snapshot filenames are identifiers, not distances: ASTRA can change their units
and origin. The retained Log file lists filenames and bunch positions (manual
section 4.12). Older runs without a Log fall back to the distribution's centre.
"""

import math
from pathlib import Path
import re

from .schemas.io import ScreenOutput


NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eEdD][+-]?\d+)?'
SCREEN = re.compile(r'\bScreen\s*\(\s*\d+\s*\)\s*=\s*(' + NUMBER + r')', re.I)
LOG_ENTRY = re.compile(
    r'^\s*[\'\"]?(?:\S*/)?run\.([+-]?\d+)\.\d{3}[\'\"]?\s+(' + NUMBER + r')(?=\s|$)'
)


def _number(text):
    return float(text.replace('D', 'e').replace('d', 'e'))


def screen_positions_from_input(input_ini: str) -> list[float]:
    output = re.search(r'&OUTPUT\b(.*?)/', input_ini, re.I | re.S)
    if output is None:
        return []
    settings = re.sub(r'![^\n]*', '', output.group(1))
    return sorted({_number(match.group(1)) for match in SCREEN.finditer(settings)})


def _logged_positions(directory: Path) -> dict[int, float]:
    positions = {}
    for path in sorted(directory.glob('run.Log.*')):
        with path.open(errors='replace') as stream:
            for line in stream:
                match = LOG_ENTRY.match(line)
                if match:
                    position = _number(match.group(2))
                    if math.isfinite(position):
                        positions[int(match.group(1))] = position
    return positions


def _bunch_position(particles) -> float | None:
    if not particles.z:
        return None
    reference_z = particles.z[0]
    # ASTRA stores z relative to the reference particle after the first row.
    # Status > 1 is the population used for ASTRA's bunch statistics.
    active = [z if index == 0 else reference_z + z
              for index, (z, status) in enumerate(zip(particles.z, particles.status or []))
              if status > 1]
    position = sum(active) / len(active) if active else reference_z
    return position if math.isfinite(position) else None


def load_screen_output(directory: str, input_ini: str, snapshots: dict) -> list[ScreenOutput]:
    requested = screen_positions_from_input(input_ini)
    if not requested:
        return []
    logged = _logged_positions(Path(directory))
    available = {}
    for identifier, particles in snapshots.items():
        available[identifier] = (particles, _bunch_position(particles), logged.get(identifier))

    screens = []
    for index, position in enumerate(requested):
        # Log positions use D12.4 (about five significant digits). Limit the
        # tolerance by neighbouring screens so a missing screen cannot borrow
        # the distribution at the next requested screen.
        tolerance = max(1e-7, abs(position) * 5.1e-5)
        neighbours = requested[max(0, index - 1):index] + requested[index + 1:index + 2]
        if neighbours:
            tolerance = min(tolerance, min(abs(position - other) for other in neighbours) * .49)
        candidates = []
        for identifier, (_, centre, log_position) in available.items():
            for actual in (log_position, centre):
                if actual is not None and abs(actual - position) <= tolerance:
                    candidates.append((abs(actual - position), identifier, actual))
        if candidates:
            _, identifier, actual = min(candidates)
            particles, _, _ = available.pop(identifier)
            screens.append(ScreenOutput(position=position, actual_position=actual, particles=particles))
        else:
            screens.append(ScreenOutput(position=position))
    return screens
