"""Live Vehicle GPS Telemetry & Geofence service implementing TelemetryProvider."""

from __future__ import annotations

import math
from uuid import UUID

from dockflow_contracts.models import ShipmentMapState, TelemetryPing


def _haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class FleetTelemetryService:
    """Tracks active vehicles, computes basic OSRM/fallback ETA, and triggers gate geofences."""

    def __init__(self, plant_coords: tuple[float, float] = (18.7557, 73.8474), geofence_m: int = 500) -> None:
        self._plant_lat, self._plant_lng = plant_coords
        self._geofence_m = geofence_m
        self._shipments: dict[UUID, ShipmentMapState] = {}
        self._vehicle_to_shipment: dict[str, UUID] = {}

    def register_shipment(self, state: ShipmentMapState) -> None:
        self._shipments[state.shipment_id] = state
        self._vehicle_to_shipment[state.vehicle_number.upper()] = state.shipment_id

    async def ingest_ping(self, ping: TelemetryPing) -> ShipmentMapState | None:
        shipment_id = ping.shipment_id or self._vehicle_to_shipment.get(ping.vehicle_number.upper())
        if shipment_id is None or shipment_id not in self._shipments:
            return None

        state = self._shipments[shipment_id]
        dist_m = _haversine_meters(ping.lat, ping.lng, self._plant_lat, self._plant_lng)
        dist_km = round(dist_m / 1000.0, 2)
        speed = ping.speed_kmph or 40.0
        eta_min = max(1, int((dist_km / max(speed, 5.0)) * 60))

        updated = state.model_copy(
            update={
                "current_lat": ping.lat,
                "current_lng": ping.lng,
                "distance_km": dist_km,
                "eta_minutes": eta_min,
                "status": "ARRIVING_AT_GATE" if dist_m <= self._geofence_m else "IN_TRANSIT",
            }
        )
        self._shipments[shipment_id] = updated
        return updated

    async def get_shipment_state(self, shipment_id: UUID) -> ShipmentMapState | None:
        return self._shipments.get(shipment_id)
