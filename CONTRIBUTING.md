# Contributing to DockFlow OSS

Welcome! This guide helps teammates get the backend, shared OCR core, and responsive frontend running in under 5 minutes.

---

## 1. Repository Layout

- `packages/contracts/` — Shared Pydantic v2 DTOs, Python `Protocol` interfaces, and `EventEnvelope` schemas (`dockflow-contracts`)
- `packages/doclens-ocr/` — Reusable Document OCR & Extraction core shared with **NyaAi** (`LogisticsPack` + `NyayaLegalPack`)
- `services/` — Modular backend domains (`auth`, `api`, `compliance`, `crm_ledger`, `erp_adapters`, `ai_ops`, `fleet_map`, `audit`, `storage`, `worker`, `mocks`)
- `apps/web/` — Apple-minimalist responsive React + TypeScript + Tailwind + MapLibre PWA
- `migrations/` — PostgreSQL 16 SQL migrations (`001_init_schema.sql`, `002_multi_org_auth.sql`)
- `evals/` — Golden extraction benchmark CLI (`run_benchmark.py`)
- `tests/` — Pytest unit, isolation, and E2E suites

---

## 2. Local Setup (No Docker Required)

### Backend + API (SQLite + Local WORM Storage by default)
```powershell
pip install -r services/requirements.txt
$env:PYTHONPATH="packages/contracts;packages/doclens-ocr;."
uvicorn services.api.main:app --reload --port 8000
```

### Frontend PWA
```powershell
npm --prefix apps/web install
npm --prefix apps/web run dev
```
Open **http://localhost:5173** and use any of the 1-click Demo Personas (`buyer@apex.local`, `seller@bharatsteel.local`, `driver@sahyadri.local`, or `buyer@kaverimotors.local`, password `dockflow123`).

### Full Docker Stack (Postgres 16 + Redis + MinIO + Mock SAP + Mock GSP)
```powershell
docker compose -f infra/docker-compose.yml up --build
```

---

## 3. Running Checks Before Pushing

```powershell
$env:PYTHONPATH="packages/contracts;packages/doclens-ocr;."
python -m pytest -v
python evals/run_benchmark.py
npm --prefix apps/web run build
```

---

## 4. Coding Rules for Clean Modularity

1. **Never bypass `packages/contracts`**: Cross-module communication goes through `Protocol` interfaces or `EventEnvelope` events.
2. **Always enforce org scoping**: Every new endpoint must accept `principal: Principal = Depends(get_current_principal)` and verify org access via `services/auth/policy.py`.
3. **Branch workflow**: Create feature branches from `main` (`feat/<area>`, `fix/<issue>`), ensure all tests and `vite build` pass before merging.
