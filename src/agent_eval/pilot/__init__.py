"""External pilot evaluation and independent reproducibility module."""

from agent_eval.pilot.protocol import (
    PILOT_TASKS,
    ExternalPilotProtocol,
    create_default_protocol,
)
from agent_eval.pilot.runner import run_external_pilot

__all__ = [
    "PILOT_TASKS",
    "ExternalPilotProtocol",
    "create_default_protocol",
    "run_external_pilot",
]
