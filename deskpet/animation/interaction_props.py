"""Handheld interactions backed by attachments in the installed base rigs."""
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class InteractionProp:
    """The grip is measured from the top left of the unmirrored attachment."""

    name: str
    label: str
    source_role: str
    grip: tuple[float, float]
    size_ratio: float  # Longest sprite edge as a fraction of the actor's visible height.


INTERACTION_PROPS = MappingProxyType({
    "clipboard": InteractionProp(
        name="板夹", label="查看板夹", source_role="缪尔赛思", grip=(.81, .73), size_ratio=.20,
    ),
})
