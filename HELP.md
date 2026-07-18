# Power System Suite Help Guide

This guide explains how to navigate the app and what each control is doing under the hood.

For in-app help, use the new multi-page help center at:
`/help/overview` (with links to `/help/getting-started`, `/help/navigation`, `/help/editor`, `/help/analysis`, `/help/results`, and `/help/troubleshooting`).

## Getting started

1. Open the app and sign in at `/login`.
2. Navigate to **Dashboard** after successful authentication.
3. Open a project and use the **Editor** to build and analyze a grid model.

If you are logged out (or your session expires), the app automatically redirects back to the login screen.

## Navigation map

The app has three main routes:

- `/login` — authentication and session setup
- `/dashboard` — project workspace list and entry point to model editing
- `/editor` — full topological editor, solver controls, results, and telemetry

### 1) Login

- Enter any email and use password `electrisim2026` with the built-in backend, or use the OAuth buttons for quick sign-in.
- If you use “Forgot?”, the app sends a reset flow request through the API and shows feedback.
- A successful login stores a session token in local browser storage and redirects to the dashboard.

### 2) Dashboard

The dashboard is your project launchpad.

- **Create Grid Workspace** opens a modal to create a new network with:
  - Project name
  - Optional description
  - A seeded starter topology
- **Project cards** show active models and let you:
  - **Open Canvas** → loads that project into editor state
  - **Decommission** → removes the project (with confirmation)
- Theme and logout controls are in the top-right header.

### 3) Editor

The editor is the core design/analysis workspace.

- **Left toolbar tools**
  - `Pointer` — select and inspect elements
  - `Bus` — add a new bus when you click the canvas
  - `Generator`, `Load`, `Line`, `Transformer` — add components by clicking a bus (for line/transformer, click two buses)
- **Canvas actions**
  - Left/Right click + drag (or click + drag empty area) pans
  - Scroll to zoom
  - `SLD` / `Map (3D)` toggle changes visualization mode
  - `Open Canvas` (from dashboard) sets the active grid for editing
- **East panel tabs**
  - `Simulate` — run solver jobs and set tolerance/iteration limits
  - `Properties` — edit selected element parameters (bus, generator, load, line, transformer)
  - `Settings` — endpoint override and optional cloud sync toggle
- **South panel**
  - **Solver Logs** — background job progress and status stream
  - **Grid State Overview** — bus voltage table and voltage profile chart

## Core grid concepts used by the UI

- **Bus**: electrical node where generators/loads/lines/transformers connect.
- **Generator**: controls local real/reactive injection.
- **Load**: consumes real/reactive power from the node.
- **Line**: transmission path with resistance/reactance/length.
- **Transformer**: voltage-level conversion and tap control.
- **Project Active Data**: the grid currently loaded on the canvas.

## Underlying simulation workflow

The app submits grid data to the backend and shows results asynchronously.

### API workflow

1. `POST /api/v1/analysis/{type}` with:
   - `project_id`
   - full grid `data`
   - `params` (`tolerance`, `max_iterations`)
2. Server returns a `job_id`.
3. Frontend polls `/api/v1/analysis/{job_id}/status` until job completion.
4. Frontend fetches final results from `/api/v1/analysis/{job_id}/results`.

### Solver modes and expected meaning

- **Power Flow (`powerflow`)**
  - Uses Pandapower Newton-Raphson AC power flow.
  - Returns bus voltages/angles and line/transformer MW/MVAr flows.
- **Three-Phase Power Flow (`threephase-powerflow`)**
  - Uses multiconductor three-phase CCI solver.
  - Prefers a matching `.pkl` network (e.g. `project_id.pkl`) if found.
  - Shows phase-level magnitudes/angles and imbalance when available.
- **Optimal Power Flow (`opf`)**
  - Adds generator/ext-grid cost terms and runs dispatch optimization.
  - Targets economic operating point under power flow constraints.
- **Short-Circuit (`short-circuit`)**
  - Computes symmetrical fault duty values (kA and MVA) per bus.
- **N-1 Contingency (`contingency`)**
  - Temporarily opens each line one at a time and checks voltage/line overload violations.

### Result interpretation quick guide

- `V_MAG` near 1.00 pu is normal.
- `VOLT_LOW` / `VOLT_HIGH` markers indicate voltage threshold breaches.
- Positive/negative MW flow direction is shown visually by arrows and value sign:
  - Positive and negative indicate direction relative to the rendered line orientation.

## Notes

- Current defaults and sample data are seeded by backend services.
- Saving in editor posts the active project state back to the server.
- Session is browser-local; keep your auth token safe.
