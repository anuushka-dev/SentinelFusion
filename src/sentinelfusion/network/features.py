from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

FEATURE_VERSION: Final = "bidirectional-flow-1"
FEATURE_NAMES = ("duration_us", "packets_forward", "packets_backward", "destination_port")
DATASET_COLUMNS = (
    "Flow Duration",
    "Total Fwd Packets",
    "Total Backward Packets",
    "Destination Port",
)
FEATURE_MAXIMA = (600_000_000, 1_000_000, 1_000_000, 65_535)


class FlowFeatures(BaseModel):
    """Observed transport-flow statistics. Directions follow the first packet."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    duration_us: Annotated[int, Field(ge=0, le=FEATURE_MAXIMA[0])]
    packets_forward: Annotated[int, Field(ge=1, le=FEATURE_MAXIMA[1])]
    packets_backward: Annotated[int, Field(ge=0, le=FEATURE_MAXIMA[2])]
    destination_port: Annotated[int, Field(ge=0, le=FEATURE_MAXIMA[3])]

    def vector(self) -> tuple[int, int, int, int]:
        return self.duration_us, self.packets_forward, self.packets_backward, self.destination_port


def weak_evidence(features: FlowFeatures) -> bool:
    """Keep the score visible but defer automation without an observed time interval."""
    return features.packets_forward + features.packets_backward < 2 or features.duration_us == 0
