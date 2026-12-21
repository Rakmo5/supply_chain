import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { Navigation, Radio, Truck } from "lucide-react";
import type { ShipmentMapState } from "../types";

interface Props {
  shipments: ShipmentMapState[];
  onSimulateTick: () => void;
  simulating: boolean;
}

const PLANT_COORDS: [number, number] = [73.8636, 18.7606]; // Pune Chakan Plant

export function LiveFleetMap({ shipments, onSimulateTick, simulating }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markersRef = useRef<maplibregl.Marker[]>([]);
  const [mapError, setMapError] = useState(false);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    try {
      const map = new maplibregl.Map({
        container: containerRef.current,
        style: {
          version: 8,
          sources: {
            osm: {
              type: "raster",
              tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
              tileSize: 256,
              attribution: "&copy; OpenStreetMap",
            },
          },
          layers: [{ id: "osm", type: "raster", source: "osm" }],
        },
        center: [73.55, 18.92],
        zoom: 8.5,
      });

      map.on("error", () => {
        // Keep graceful overlay if offline
      });

      new maplibregl.Marker({ color: "#1D1D1F" })
        .setLngLat(PLANT_COORDS)
        .setPopup(new maplibregl.Popup().setText("Pune Chakan Plant (1000)"))
        .addTo(map);

      mapRef.current = map;
      return () => {
        map.remove();
        mapRef.current = null;
      };
    } catch {
      setMapError(true);
    }
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    markersRef.current.forEach((m) => m.remove());
    markersRef.current = [];

    shipments.forEach((sh) => {
      if (sh.current_lat == null || sh.current_lng == null) return;
      const color = sh.status === "ARRIVING_AT_GATE" ? "#10B981" : "#4F46E5";
      const marker = new maplibregl.Marker({ color })
        .setLngLat([sh.current_lng, sh.current_lat])
        .setPopup(
          new maplibregl.Popup().setHTML(
            `<strong>${sh.vehicle_number ?? "Truck"}</strong><br/>PO ${sh.po_number ?? "N/A"}<br/>ETA: ${sh.eta_minutes ?? "?"} min`
          )
        )
        .addTo(map);
      markersRef.current.push(marker);
    });
  }, [shipments]);

  return (
    <div className="glass-card rounded-3xl overflow-hidden flex flex-col">
      <div className="px-5 py-4 flex flex-wrap items-center justify-between gap-3 border-b border-black/5">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <Navigation className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-[#1D1D1F]">Live Fleet & Gate ETA</h2>
            <p className="text-xs text-[#6E6E73]">Real-time vehicle pins · 500m arrival geofence</p>
          </div>
        </div>
        <button
          onClick={onSimulateTick}
          disabled={simulating}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-medium bg-[#1D1D1F] text-white hover:bg-black/80 transition disabled:opacity-50 cursor-pointer"
        >
          <Radio className="w-3.5 h-3.5" />
          {simulating ? "Updating GPS..." : "Simulate GPS Ping"}
        </button>
      </div>

      <div className="relative h-64 sm:h-72 w-full bg-[#EAEAF0]">
        {!mapError ? (
          <div ref={containerRef} className="w-full h-full" />
        ) : (
          <div className="w-full h-full flex items-center justify-center text-xs text-[#6E6E73]">
            Map preview unavailable offline — showing live telemetry cards below
          </div>
        )}
      </div>

      <div className="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
        {shipments.map((sh) => (
          <div
            key={sh.shipment_id}
            className="rounded-2xl bg-white/80 border border-black/5 px-4 py-3 flex items-center justify-between gap-3"
          >
            <div className="flex items-center gap-3 min-w-0">
              <div
                className={`h-9 w-9 rounded-2xl flex items-center justify-center shrink-0 ${
                  sh.status === "ARRIVING_AT_GATE"
                    ? "bg-emerald-50 text-emerald-600"
                    : "bg-indigo-50 text-indigo-600"
                }`}
              >
                <Truck className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <div className="text-sm font-semibold text-[#1D1D1F] truncate">
                  {sh.vehicle_number || "Unassigned"}
                </div>
                <div className="text-xs text-[#6E6E73] truncate">
                  {sh.vendor_name || "Supplier"} · PO {sh.po_number || "—"}
                </div>
              </div>
            </div>
            <div className="text-right shrink-0">
              <div className="text-sm font-semibold tabular-nums text-[#1D1D1F]">
                {sh.eta_minutes != null ? `${sh.eta_minutes} min` : "Arrived"}
              </div>
              <div className="text-[11px] text-[#6E6E73] tabular-nums">
                {sh.distance_km != null ? `${sh.distance_km} km` : sh.status}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
