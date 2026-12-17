"""DomainPack registry so doclens-ocr loads Logistics or Legal packs cleanly."""

from __future__ import annotations

from dockflow_contracts.protocols import DomainPack

_PACK_REGISTRY: dict[str, DomainPack] = {}


def register_pack(pack: DomainPack) -> None:
    """Register a domain pack by its unique pack.name."""
    _PACK_REGISTRY[pack.name] = pack


def get_pack(name: str) -> DomainPack:
    """Retrieve a registered DomainPack or raise KeyError."""
    if name not in _PACK_REGISTRY:
        available = ", ".join(sorted(_PACK_REGISTRY)) or "none"
        raise KeyError(f"Unknown DomainPack '{name}'. Available: {available}")
    return _PACK_REGISTRY[name]
