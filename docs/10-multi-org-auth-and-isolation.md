# 10 — Multi-Organization Tenancy & 3-Party Collaboration (`Buyer` · `Seller` · `Transporter`)

## 1. Two-Layer Isolation Model

DockFlow isolates data along two axes simultaneously:

1. **Cross-Tenant Isolation**: Separate Buyer organizations (e.g., *Apex Manufacturing* vs. *Kaveri Motors*) never see each other's Purchase Orders, Goods Receipts, Documents, Fleet Shipments, or Notifications.
2. **3-Party Collaboration Around One Order**: For a single Purchase Order / Shipment, up to three distinct organizations collaborate with scoped permissions:

| Org Type | Sees | Can Do | Hidden / Forbidden |
| :--- | :--- | :--- | :--- |
| **BUYER** | Their own POs, GRs, incoming runs, linked shipments | Create POs, review/edit extractions, **Supervisor Override**, reject, post GRs | Other Buyers' orders/docs |
| **SELLER** | POs assigned to their `seller_org_id`, dispatches, GR statuses | Upload Challan & E-Way Bill, fix extraction fields on their own uploads | Other Vendors, Buyer's other POs, Buyer stock levels |
| **TRANSPORTER** | Only `shipments` & `runs` assigned to their `transporter_org_id` | Upload Lorry Receipt (LR), send GPS pings, view gate ETA | **Commercial PO endpoints (`403`)**, `po_number` masked on fleet API, cannot override |

---

## 2. Authentication & Enforcement Flow

- **JWT (HS256) + `bcrypt`**: Issued by `/api/v1/auth/login` and `/api/v1/auth/register` carrying `user_id`, `org_id`, `org_type`, and `role`.
- **Automatic Org Binding**: When a Seller uploads a Challan referencing `PO 4500019283` and `Vehicle MH12AB1234`, `services/worker/tasks.py` (`_bind_run_orgs_and_shipment`) binds `buyer_org_id`, `seller_org_id`, and `transporter_org_id` on the `runs` row automatically.
- **Scoped Real-Time WebSockets**: `/ws/events?token=<jwt>` registers the socket under `principal.org_id`, and `InMemoryEventBus` broadcasts `EventEnvelope` payloads strictly to `target_org_ids`.
- **Postgres Defense-in-Depth**: `migrations/002_multi_org_auth.sql` adds `organizations`, `users`, `org_memberships`, and indexes across `buyer_org_id`, `seller_org_id`, and `transporter_org_id`.

---

## 3. Seeded Demo Accounts (Password: `dockflow123`)

| Email | Organization | `org_type` | `role` |
| :--- | :--- | :--- | :--- |
| `buyer@apex.local` | Apex Manufacturing | `BUYER` | `SUPERVISOR` |
| `seller@bharatsteel.local` | Bharat Steel Works Pvt Ltd | `SELLER` | `OPERATOR` |
| `driver@sahyadri.local` | Sahyadri Cargo Fleet | `TRANSPORTER` | `DRIVER` |
| `buyer@kaverimotors.local` | Kaveri Motors (Isolated Org #2) | `BUYER` | `SUPERVISOR` |
