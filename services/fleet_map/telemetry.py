"""Live Vehicle GPS Telemetry, OSRM ETA, Geofence Triggers & Route Simulator."""

from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dockflow_contracts.models import ShipmentMapState, TelemetryPing
from services.db.models import NotificationRow, PlantRow, ShipmentRow, VehicleTelemetryRow


def _haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


async def compute_eta_and_route(
    cur_lat: float,
    cur_lng: float,
    dest_lat: float,
    dest_lng: float,
    speed_kmph: float | None = None,
) -> tuple[float, int, dict | None]:
    """Use OSRM when reachable; gracefully fall back to haversine distance/ETA."""
    osrm_url = os.getenv("OSRM_BASE_URL", "").strip().rstrip("/")
    if osrm_url and os.getenv("OSRM_LIVE_ENABLED", "false").lower() == "true":
        try:
            url = f"{osrm_url}/route/v1/driving/{cur_lng},{cur_lat};{dest_lng},{dest_lat}"
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(url, params={"overview": "simplified", "geometries": "geojson"})
                if resp.status_code == 200:
                    routes = resp.json().get("routes", [])
                    if routes:
                        dist_km = round(routes[0]["distance"] / 1000.0, 2)
                        eta_min = max(1, int(routes[0]["duration"] / 60.0))
                        return dist_km, eta_min, routes[0].get("geometry")
        except Exception:
            pass

    dist_km = round(_haversine_meters(cur_lat, cur_lng, dest_lat, dest_lng) / 1000.0, 2)
    spd = speed_kmph or 42.0
    eta_min = max(1, int((dist_km / max(spd, 5.0)) * 60)) if dist_km > 0.1 else 0
    geojson = {
        "type": "LineString",
        "coordinates": [[cur_lng, cur_lat], [dest_lng, dest_lat]],
    }
    return dist_km, eta_min, geojson


class DbFleetTelemetryService:
    """DB-backed live GPS tracker with geofence arrival notifications & simulator."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def ingest_ping(self, ping: TelemetryPing) -> tuple[ShipmentMapState | None, bool]:
        """Store GPS ping, update shipment ETA/status, and return (state, entered_geofence)."""
        query = (
            select(ShipmentRow).where(ShipmentRow.shipment_id == str(ping.shipment_id))
            if ping.shipment_id
            else select(ShipmentRow).where(ShipmentRow.vehicle_number == ping.vehicle_number.upper()).limit(1)
        )
        shipment = await self._session.scalar(query)
        if shipment is None:
            return None, False

        plant = await self._session.get(PlantRow, shipment.plant_code or "1000")
        dest_lat = plant.lat if plant else 18.7606
        dest_lng = plant.lng if plant else 73.8636
        geofence_m = plant.geofence_m if plant else int(os.getenv("GEOFENCE_ARRIVAL_METERS", "500"))

        dist_m = _haversine_meters(ping.lat, ping.lng, dest_lat, dest_lng)
        dist_km, eta_min, route_geo = await compute_eta_and_route(
            ping.lat, ping.lng, dest_lat, dest_lng, ping.speed_kmph
        )

        prev_status = shipment.status
        entered_geofence = dist_m <= geofence_m and prev_status not in ("ARRIVING_AT_GATE", "AT_DOCK", "RECEIVED")
        new_status = "ARRIVING_AT_GATE" if dist_m <= geofence_m else "IN_TRANSIT"

        shipment.current_lat = ping.lat
        shipment.current_lng = ping.lng
        shipment.distance_km = dist_km
        shipment.eta_minutes = eta_min
        shipment.route_geojson = route_geo
        shipment.status = new_status
        shipment.last_ping_at = ping.recorded_at

        self._session.add(
            VehicleTelemetryRow(
                shipment_id=shipment.shipment_id,
                vehicle_number=ping.vehicle_number.upper(),
                lat=ping.lat,
                lng=ping.lng,
                speed_kmph=ping.speed_kmph,
                heading_deg=ping.heading_deg,
                source=ping.source,
                recorded_at=ping.recorded_at,
            )
        )

        if entered_geofence:
            for target_org in {
                o for o in (shipment.buyer_org_id, shipment.seller_org_id, shipment.transporter_org_id) if o
            }:
                self._session.add(
                    NotificationRow(
                        org_id=target_org,
                        plant_code=shipment.plant_code,
                        event_type="TRUCK_ARRIVING",
                        title=f"Truck {shipment.vehicle_number} at Gate",
                        body=f"Vehicle {shipment.vehicle_number} (PO {shipment.po_number or 'N/A'}) entered plant geofence.",
                        deep_link="/",
                    )
                )

        await self._session.flush()
        return self._to_dto(shipment), entered_geofence

    async def simulate_step(
        self, step_fraction: float = 0.25, org_id: str | None = None
    ) -> list[tuple[ShipmentMapState, bool, list[str]]]:
        """Advance active simulated/in-transit trucks visible to org_id (or all if None)."""
        stmt = select(ShipmentRow).where(ShipmentRow.status.in_(["DISPATCHED", "IN_TRANSIT"]))
        if org_id:
            stmt = stmt.where(
                (ShipmentRow.buyer_org_id == org_id)
                | (ShipmentRow.seller_org_id == org_id)
                | (ShipmentRow.transporter_org_id == org_id)
            )
        rows = (await self._session.scalars(stmt)).all()
        updates: list[tuple[ShipmentMapState, bool, list[str]]] = []
        now = datetime.now(timezone.utc)
        for sh in rows:
            if sh.current_lat is None or sh.current_lng is None:
                continue
            plant = await self._session.get(PlantRow, sh.plant_code or "1000")
            dest_lat = plant.lat if plant else 18.7606
            dest_lng = plant.lng if plant else 73.8636
            next_lat = sh.current_lat + (dest_lat - sh.current_lat) * step_fraction
            next_lng = sh.current_lng + (dest_lng - sh.current_lng) * step_fraction
            ping = TelemetryPing(
                vehicle_number=sh.vehicle_number or "MH12AB1234",
                shipment_id=UUID(sh.shipment_id),
                lat=next_lat,
                lng=next_lng,
                speed_kmph=45.0,
                source="SIMULATOR",
                recorded_at=now,
            )
            state, arrived = await self.ingest_ping(ping)
            if state is not None:
                orgs = [o for o in (sh.buyer_org_id, sh.seller_org_id, sh.transporter_org_id) if o]
                updates.append((state, arrived, orgs))
        return updates

    def _to_dto(self, sh: ShipmentRow) -> ShipmentMapState:
        return ShipmentMapState(
            shipment_id=UUID(sh.shipment_id),
            vehicle_number=sh.vehicle_number or "",
            status=sh.status,  # type: ignore[arg-type]
            current_lat=sh.current_lat,
            current_lng=sh.current_lng,
            eta_minutes=sh.eta_minutes,
            distance_km=sh.distance_km,
            route_geojson=sh.route_geojson,
        )


class FleetTelemetryService:
    """In-memory TelemetryProvider retained for lightweight unit tests."""

    def __init__(self, plant_coords: tuple[float, float] = (18.7606, 73.8636), geofence_m: int = 500) -> None:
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
        eta_min = max(1, int((dist_km / max(speed, 5.0)) * 60)) if dist_m > self._geofence_m else 0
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
