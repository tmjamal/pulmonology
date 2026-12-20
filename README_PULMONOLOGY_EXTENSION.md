# Pulmonology Extension Bundle for `C:\cardiology`

Unzip this archive directly into `C:\cardiology` to add the pulmonology models, SQL PFT aggregator adapter, device catalog, API routes, frontend workspace components, and unit tests.

## Included Files
* `backend/cardiohub/models/pulmonary.py` — Canonical models for connected devices, PFT observation bundles, and unified patient records.
* `backend/cardiohub/edge_gateway/adapters/pft_sql_aggregator.py` — Polling/normalization adapter for MGC AscentConnect (`Ascent`), Medisoft HypAir (`ExpAir`), and Vyaire SentrySuite.
* `backend/cardiohub/edge_gateway/pulmonary_catalog.py` — Default connected pulmonology device registry (PFT, sleep/PSG, chest CT/HRCT, bronchoscopy/EBUS, ABG/LIS).
* `backend/cardiohub/api/pulmonary_routes.py` — FastAPI router for `/api/pulmonary/devices`, `/api/pulmonary/devices/{device_id}/poll`, and `/api/pulmonary/patients/{patient_id}/complete`.
* `frontend/src/components/ConnectedDevicesView.tsx` — Connected devices filterable inventory and sync trigger component.
* `frontend/src/components/PatientClinicalWorkspace.tsx` — Unified patient workspace covering overview, diagnostics, lab tests, scans/imaging, and connected devices.
* `tests/test_pulmonary_models_and_adapter.py` — Unit tests for device catalog and PFT SQL aggregator.
