# 06 — Experience Layer: Apple-Minimalist Universal UI, Live Map & Alerts

## 1. Design Philosophy: Calm, Apple-Inspired & Built for Non-Tech Users

Warehouse gate clerks, truck drivers, and plant supervisors shouldn't have to decipher ERP codes or dense tables. The Experience Layer follows **four UX rules**:

1. **Progressive Disclosure**: Every shipment starts as a clean **AI Summary Card** (*"Bharat Steel · 500 Rods · All Verified · 12 mins away"*). Raw fields, bounding boxes, and SAP/CRM references live one tap deeper—never cluttering the main view.
2. **Apple-Inspired Minimalist Aesthetic**:
   - Crisp off-white / warm-slate canvas (`#F5F5F7` light, `#0B0C10` optional dark), elevated frosted-glass cards (`backdrop-blur`), generous breathing room, `1px` hairline borders, and clean system/Inter typography (`tabular-nums` for quantities & prices).
   - Color is reserved strictly for meaning: Emerald (`Verified`), Amber (`Needs Check`), Coral Red (`Blocked / Exception`), Indigo (`Live Transit`).
3. **Plain Language Over Jargon**: Show `"50 units more than ordered"` instead of `"QTY_OUT_OF_TOLERANCE"`, and `"Truck arriving in 12 min"` instead of raw lat/lng coordinates.
4. **Universal Device Responsiveness (PWA)**: One React + Tailwind codebase adapts gracefully from **Mobile Gate Camera (< 640px)** -> **Tablet Dock View (640–1024px)** -> **Desktop Command Center (> 1024px)**.

---

## 2. Responsive Breakpoints & Device Workflows

### 2.1 Mobile Phone (`< 640px` — Gate Clerk / Driver / On-the-Go Supervisor)
- **Bottom Tab Bar (4 icons)**: `Now` (Live Arrivals & Notifications) | `Scan` (One-tap Camera Upload) | `Map` (Live Trucks) | `Queue` (Items needing attention).
- **Camera-First Gate Capture**: Tapping `Scan` opens the native camera (`capture="environment"`), auto-crops/uploads to `/intake/upload`, and shows live extraction progress.
- **Swipe / 1-Tap Triage Cards**: Supervisors receive an instant alert -> open a clean bottom-sheet card showing the AI summary, photo thumbnail, and two large thumb-friendly buttons: **Approve & Post** or **Flag / Reject**.

### 2.2 Tablet (`640px – 1024px` — Warehouse Dock Supervisor)
- **2-Column Adaptive Grid**: Live shipment cards & compact MapLibre map side-by-side, with slide-over drawer for reviewing low-confidence fields without leaving the dock view.

### 2.3 Desktop (`> 1024px` — Operations Command Center)
- **Home / Command Center (`/`)**:
  - Top KPI Pills (Auto-Post %, Avg Dwell Time, Active Trucks, Open Exceptions).
  - **Live Fleet Map (`MapLibre GL JS`)** showing active trucks in transit, color-coded routes, OSRM ETAs, and plant geofences.
  - **Live Activity Feed** powered by WebSockets showing instant arrivals and AI briefs.
- **Split-Pane Review & Correct (`/runs/:runId/review`)**:
  - Left: Interactive `pdfjs-dist` + SVG bounding-box viewer (click any field -> auto-zoom & highlight).
  - Right: Clean editable form with low-confidence fields pinned at the top and one-click **PO / Material Value Help**.
- **Exception Resolution & Audit Timeline (`/runs/:runId/audit`)**:
  - Side-by-side comparison (*Document vs. Purchase Order vs. E-Way Bill*), Supervisor Override (with required reason), and SHA-256 verified timeline.

---

## 3. Real-Time Notifications & Alert Channels

### 3.1 In-App Instant Notifications (WebSocket + SSE Fallback)
- Connected clients subscribe to `/ws/events?plant=1000`.
- **Triggers**:
  1. `bill.received` -> Subtle top pill toast: *"New Delivery Challan arrived from Bharat Steel (WhatsApp)"*.
  2. `bill.ai_brief_ready` -> Card smoothly updates with AI summary & risk badge.
  3. `telemetry.truck_arriving` -> Notification when truck crosses `500m` plant geofence.
  4. `exception.raised` -> Attention badge increments + audio/haptic chime (optional).

### 3.2 External Alerts & SLA Escalation
- Every `EXCEPTION` sets a `30`-minute SLA timer (scheduled via Dramatiq delayed task).
- **Teams Adaptive Card**: Clean summary card with `Open in Command Center` deep link.
- **WhatsApp Business Cloud Template (`dockflow_exception_alert_v1`)**: Pre-approved utility template sent to assigned plant leads with mobile-friendly deep link.
