# 08 — Shared `doclens-ocr` & AI Operations / Fleet Telemetry Specification

## 1. Shared Modular OCR Core (`doclens-ocr`)

Both **`supply_chain_CRM` (DockFlow)** and **`NyaAi`** share the exact same FastAPI + Pydantic v2 foundation (confirmed in `NyaAi/backend/requirements.txt`). `doclens-ocr` is designed as a standalone package and HTTP service so we **build OCR once and use it everywhere**.

### 1.1 Dual-Mode Packaging (Decision 2A)
```text
doclens-ocr/
├── pyproject.toml                  # pip install -e ../doclens-ocr
└── doclens_ocr/
    ├── core/
    │   ├── preprocess.py           # OpenCV deskew, CLAHE thermal denoise, PDF 300 DPI render
    │   ├── qr_barcode.py           # pyzbar / zxing-cpp EWB & generic QR decoder
    │   ├── layout_ocr.py           # IBM Docling (TableFormer) + PaddleOCR (EN + Devanagari/HI)
    │   ├── llm_mapper.py           # Swappable Ollama / Gemini / Groq / OpenAI Pydantic extractor
    │   └── confidence.py           # Composite per-field confidence + bbox mapper
    ├── packs/
    │   ├── base.py                 # DomainPack Protocol (classify_rules, schemas, normalizers)
    │   ├── logistics_pack.py       # Challan, E-Way Bill, Lorry Receipt, Bill of Lading
    │   └── nyaya_legal_pack.py     # FIR, Court Orders, Judgments, Contracts, Hindi/EN OCR
    └── server/
        └── app.py                  # Standalone FastAPI microservice (/v1/ocr/extract, /health)
```

### 1.2 Shared Extraction Contract
```python
class BoundingBox(BaseModel):
    page: int
    x1: float  # normalized 0.0..1.0
    y1: float
    x2: float
    y2: float

class ExtractionResult(BaseModel):
    document_sha256: str
    pack_name: str                   # "logistics" | "nyaya_legal"
    doc_type: str
    classification_confidence: float
    extractor_tier: Literal["QR", "DOCLING_PADDLE", "HYBRID_VLM"]
    raw_text: str
    markdown_tables: list[str]
    qr_payloads: list[dict[str, Any]]
    structured_data: dict[str, Any]  # Validated against Pack's Pydantic schema
    field_confidences: dict[str, float]
    bounding_boxes: dict[str, BoundingBox]
    processing_ms: int
```

### 1.3 How `NyaAi` Consumes `doclens-ocr`
- `NyaAi` currently uses `pypdf` for digital PDFs and `groq`/`google-generativeai` for LLM analysis.
- By plugging in `doclens-ocr` with `pack_name="nyaya_legal"`, `NyaAi` automatically gains:
  1. Scanned FIR / court-order OCR (English + Hindi/Devanagari via PaddleOCR).
  2. Multi-column legal table & stamp resilience (Docling `DocLayNet`).
  3. Exact bounding-box citations (`page`, `[x1, y1, x2, y2]`) so `NyaAi` can highlight the exact paragraph in a scanned judgment!
  4. Zero code duplication—bug fixes or GPU optimizations in `doclens-ocr` benefit both projects immediately.

---

## 2. AI Operations Synthesizer Layer (Pre-Experience Layer)

Sitting immediately before the Experience Layer, the **AI Operations Synthesizer** converts raw OCR JSON, validation outputs, and live GPS telemetry into clear, human-friendly intelligence for non-technical users.

### 2.1 Core Responsibilities
1. **Plain-English Arrival Briefs** *(generated on every new run & updated after validation)*:
   - *Example*: `"Bharat Steel · PO-45001 · 500 Steel Rods. All 3 documents verified. Truck MH12AB1234 is 18 mins away on NH-48."`
   - *Exception Example*: `"Action needed: Challan shows 550 units (+10% above PO limit of 500). Tap to adjust or request supervisor override."`
2. **Smart Shipment Organization**:
   - Groups separate WhatsApp photos, emailed PDFs, and gate scans into one unified **Shipment Card** keyed by `group_id` / `vehicle_number` / `po_number`.
3. **Anomaly & Supplier Pattern Summaries**:
   - Periodic lightweight summaries stored in `ai_briefs` (e.g., *"3 suppliers had E-Way Bill vehicle mismatches this week"*).
4. **Swappable Provider Pattern (Decision 4A)**:
   - Uses the same provider abstraction (`ollama` local by default for sensitive data, or `groq` / `gemini` / `openai` when configured) with strict Pydantic JSON outputs so UI cards never break.

---

## 3. Real-Time Map, Vehicle GPS & Future Route Optimization

### 3.1 Live Map Stack (Open Source)
- **Frontend Map**: `MapLibre GL JS` (BSD-3-Clause) with OpenStreetMap / Protomaps vector tiles (no Google Maps API key billing required).
- **Routing & ETA Engine**: Self-hosted or public **OSRM** (`Open Source Routing Machine`) calculating driving distance and real-time ETA from `(truck_lat, truck_lng)` -> `(plant_lat, plant_lng)`.

### 3.2 `TelemetryProvider` Interface (Decision 5A)
```python
class TelemetryPing(BaseModel):
    vehicle_number: str
    shipment_id: UUID | None
    lat: float
    lng: float
    speed_kmph: float | None
    heading_deg: float | None
    source: Literal["SIMULATOR", "GPS_WEBHOOK", "DRIVER_PWA", "FASTAG"]
    recorded_at: datetime

class TelemetryProvider(Protocol):
    async def ingest_ping(self, ping: TelemetryPing) -> None: ...
    async def get_latest_route_state(self, shipment_id: UUID) -> ShipmentMapState: ...
```
- **MVP Sources**:
  1. **GPS Webhook (`/api/v1/telemetry/gps`)**: Accepts standard JSON pings from truck GPS vendors or driver mobile PWA.
  2. **Built-in Route Simulator**: Moves demo trucks along real road coordinates between supplier city and plant so you can demo live map tracking + geofence arrival alerts without physical GPS hardware!
- **Geofence Triggers**:
  - When distance to plant `< 500m`, emit `shipment.arriving_at_gate` -> UI pops the shipment's Review/Approve card to the top of the gate clerk's mobile screen.

### 3.3 Future Optimization Hooks (v2 Ready)
Because `shipments` stores `(origin_lat, origin_lng, dest_lat, dest_lng, dock_window, weight_kg)` and routes use OSRM distance matrices:
- **Route & Multi-Stop Optimization**: Drop in **Google OR-Tools** or **VROOM** (BSD-2) to compute optimal milk-run pickups and avoid congested corridors.
- **Dynamic Dock Slot Scheduling**: Match predicted OSRM ETA with warehouse dock capacity to eliminate truck queues.

---

## 4. Real-Time Experience Layer Notifications

- **Transport**: Redis Pub/Sub -> FastAPI **WebSocket** (`/ws/events?plant=1000`) with automatic **SSE fallback** (`/api/v1/events/stream`).
- **Instant Events Pushed to UI**:
  - `bill.received` -> Instant toast notification + counter badge increment (*"New Delivery Challan from Bharat Steel arrived via WhatsApp"*).
  - `bill.ai_brief_ready` -> Card updates with AI summary & status pill.
  - `telemetry.vehicle_updated` -> Smoothly animates truck marker on the live map.
  - `exception.raised` / `exception.escalated` -> High-priority alert banner + outbound Teams/WhatsApp notification.
