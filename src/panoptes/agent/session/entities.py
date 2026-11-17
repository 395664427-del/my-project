"""Canonical anonymous entity, tracklet and holding API for 043 T076.

The implementation lives in :mod:`entity_tools`; this module is the stable domain
facade, not a second registry or store.
"""
from .entity_tools import (
    ContinuityCandidate,
    CrossTrackMergeError,
    DetectionRecord,
    EntityCounts,
    EntityRegistry,
    EntityToolError,
    Handover,
    HandoverEvidence,
    HolderLookup,
    Holding,
    HoldingEvidence,
    HoldingHandoverLedger,
    IdSwitchMergeError,
    InvalidHandoverBinding,
    InvalidHoldingBinding,
    TrackletRecord,
    UniqueEntityRecord,
)

__all__ = [
    "ContinuityCandidate",
    "CrossTrackMergeError",
    "DetectionRecord",
    "EntityCounts",
    "EntityRegistry",
    "EntityToolError",
    "Handover",
    "HandoverEvidence",
    "HolderLookup",
    "Holding",
    "HoldingEvidence",
    "HoldingHandoverLedger",
    "IdSwitchMergeError",
    "InvalidHandoverBinding",
    "InvalidHoldingBinding",
    "TrackletRecord",
    "UniqueEntityRecord",
]
