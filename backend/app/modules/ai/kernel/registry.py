"""The one Capability Registry. Gateway and kernel share it; there is no
second catalog to drift. Registration is validated and fail-closed, the
registry freezes at startup, and per-skill catalogs stay small (the model
chooses worse as the catalog grows)."""

from __future__ import annotations

from .contract import CapabilityContract, RiskLevel


class RegistryError(ValueError):
    """Invalid, duplicate, frozen, or unknown capability registration/lookup."""


class CapabilityRegistry:
    def __init__(self) -> None:
        self._by_name: dict[str, CapabilityContract] = {}
        self._frozen = False

    def register(self, contract: CapabilityContract) -> CapabilityContract:
        if self._frozen:
            raise RegistryError("registry is frozen; capabilities register at startup only")
        errors = contract.validate()
        if errors:
            raise RegistryError(f"invalid contract {contract.name!r}: " + "; ".join(errors))
        if contract.name in self._by_name:
            raise RegistryError(f"duplicate capability {contract.name!r}")
        self._by_name[contract.name] = contract
        return contract

    def freeze(self) -> None:
        self._frozen = True

    @property
    def frozen(self) -> bool:
        return self._frozen

    def get(self, name: str) -> CapabilityContract:
        try:
            return self._by_name[name]
        except KeyError:
            raise RegistryError(f"unknown capability {name!r}") from None

    def find(self, name: str) -> CapabilityContract | None:
        return self._by_name.get(name)

    def for_skill(self, skill: str) -> tuple[CapabilityContract, ...]:
        """The small catalog one skill may see. L5 never appears in a catalog."""
        return tuple(
            c
            for c in self._sorted()
            if skill in c.allowed_skills and c.risk is not RiskLevel.L5_FORBIDDEN
        )

    def all(self) -> tuple[CapabilityContract, ...]:
        return self._sorted()

    def snapshot(self) -> list[dict]:
        """Deterministic, generated view for system knowledge / audits.
        Generated from the registry so docs can never drift from the code."""
        return [
            {
                "name": c.name,
                "owner": c.owner,
                "risk": c.risk.name,
                "permission": c.permission,
                "allowed_skills": sorted(c.allowed_skills),
                "reversibility": c.reversibility.value,
                "idempotency": c.idempotency.value,
                "verification": c.verification.value,
                "probe": c.probe.kind.value,
                "rollout_flag": c.rollout.flag,
                "rollout_stage": c.rollout.stage.value,
                "external": c.external,
                "moves_money": c.moves_money,
            }
            for c in self._sorted()
        ]

    def _sorted(self) -> tuple[CapabilityContract, ...]:
        return tuple(self._by_name[name] for name in sorted(self._by_name))
