"""Gradual activation + model bakeoff preparation for Brand Marketing.

Flags OFF by default, fake provider only, no live calls, no publishing.
See README.md in this package and docs/MARKETING_ACTIVATION_BAKEOFF.md.
"""

from app.modules.marketing.activation.stages import (
    ActivationConfig,
    ActivationRefused,
    ActivationStage,
    Capability,
    capabilities_for,
    resolve_config,
    validate_stage_change,
)

__all__ = [
    "ActivationConfig",
    "ActivationRefused",
    "ActivationStage",
    "Capability",
    "capabilities_for",
    "resolve_config",
    "validate_stage_change",
]
