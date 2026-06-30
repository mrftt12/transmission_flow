import uuid
import os
import json
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(
    title="ElectriSim Core API",
    description="Structured FastAPI Backend for Pandapower simulation and load flow diagnostics",
    version="1.0.0"
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Unified Response Envelope Schema
class ResponseEnvelope(BaseModel):
    success: bool
    data: Optional[Any] = None
    error: Optional[str] = None

# Component schemas
class BusSchema(BaseModel):
    id: str
    name: str
    x: float
    y: float
    base_kv: float
    type: str

class GeneratorSchema(BaseModel):
    id: str
    bus_id: str
    name: str
    p_mw: float
    q_mvar: float
    v_set_pu: float

class LoadSchema(BaseModel):
    id: str
    bus_id: str
    name: str
    p_mw: float
    q_mvar: float

class LineSchema(BaseModel):
    id: str
    from_bus: str
    to_bus: str
    name: str
    r_pu: float
    x_pu: float
    length_km: float

class ProjectDataSchema(BaseModel):
    buses: List[BusSchema]
    generators: List[GeneratorSchema]
    loads: List[LoadSchema]
    lines: List[LineSchema]

class ProjectSchema(BaseModel):
    id: Optional[str] = None
    name: str
    description: str
    data: ProjectDataSchema

class LoginRequest(BaseModel):
    email: str
    password: str

# In-memory mock store
projects_store: List[Dict[str, Any]] = [
    {
        "id": "WEST_COAST_GRID",
        "name": "West Coast Grid Primary",
        "description": "Main transmission topology with hydro/gas generators.",
        "data": {
            "buses": [
                {"id": "BUS_1", "name": "Slack Bus 1", "x": 200, "y": 150, "base_kv": 115, "type": "slack"},
                {"id": "BUS_2", "name": "Load Bus 2", "x": 200, "y": 350, "base_kv": 115, "type": "pq"},
                {"id": "BUS_3", "name": "PV Gen Bus 3", "x": 500, "y": 150, "base_kv": 115, "type": "pv"},
                {"id": "BUS_4", "name": "Load Bus 4", "x": 500, "y": 350, "base_kv": 115, "type": "pq"}
            ],
            "generators": [
                {"id": "GEN_1", "bus_id": "BUS_1", "name": "Hydro Gen G1", "p_mw": 80, "q_mvar": 25, "v_set_pu": 1.05},
                {"id": "GEN_2", "bus_id": "BUS_3", "name": "Thermal Gen G2", "p_mw": 120, "q_mvar": 40, "v_set_pu": 1.02}
            ],
            "loads": [
                {"id": "LOAD_1", "bus_id": "BUS_2", "name": "Substation Load A", "p_mw": 90, "q_mvar": 30},
                {"id": "LOAD_2", "bus_id": "BUS_4", "name": "Industrial Load B", "p_mw": 100, "q_mvar": 45}
            ],
            "lines": [
                {"id": "LINE_1", "from_bus": "BUS_1", "to_bus": "BUS_2", "name": "Main Line L1", "r_pu": 0.02, "x_pu": 0.06, "length_km": 15},
                {"id": "LINE_2", "from_bus": "BUS_1", "to_bus": "BUS_3", "name": "Intertie L2", "r_pu": 0.01, "x_pu": 0.04, "length_km": 10},
                {"id": "LINE_3", "from_bus": "BUS_2", "to_bus": "BUS_4", "name": "Distribution L3", "r_pu": 0.03, "x_pu": 0.09, "length_km": 25},
                {"id": "LINE_4", "from_bus": "BUS_3", "to_bus": "BUS_4", "name": "Backup Tie L4", "r_pu": 0.015, "x_pu": 0.05, "length_km": 12}
            ]
        }
    }
]

# Load Hawaii grid from json if exists
try:
    hawaii_json_path = os.path.join(os.path.dirname(__file__), "hawaii_grid.json")
    if os.path.exists(hawaii_json_path):
        with open(hawaii_json_path, "r") as f:
            hawaii_project = json.load(f)
            # Add to projects_store
            projects_store.insert(0, hawaii_project)
            print("[SUCCESS] Loaded Hawaii Oahu grid from hawaii_grid.json into Python store!")
except Exception as e:
    print(f"[ERROR] Failed to load Hawaii grid: {e}")

jobs_store: Dict[str, Dict[str, Any]] = {}

@app.get("/")
def read_root():
    return {"message": "ElectriSim Fast API Active"}

@app.post("/api/v1/auth/login", response_model=ResponseEnvelope)
def login(payload: LoginRequest):
    if payload.email and payload.password == "electrisim2026":
        return ResponseEnvelope(
            success=True,
            data={
                "token": "jwt-terminal-secure-key-100",
                "user": {
                    "id": "eng-01",
                    "email": payload.email,
                    "name": "Sarah Jenkins",
                    "role": "Grid Control Chief"
                }
            }
        )
    return ResponseEnvelope(success=False, error="Invalid credentials or key mismatch.")

@app.get("/api/v1/projects", response_model=ResponseEnvelope)
def get_projects():
    return ResponseEnvelope(success=True, data=projects_store)

@app.post("/api/v1/projects", response_model=ResponseEnvelope)
def create_or_update_project(project: ProjectSchema):
    if not project.id:
        new_id = f"PROJ_{len(projects_store) + 1}"
        new_proj = project.dict()
        new_proj["id"] = new_id
        projects_store.insert(0, new_proj)
        return ResponseEnvelope(success=True, data=new_proj)
    else:
        for p in projects_store:
            if p["id"] == project.id:
                p.update(project.dict())
                return ResponseEnvelope(success=True, data=p)
        raise HTTPException(status_code=404, detail="Project not found")

@app.post("/api/v1/analysis/{analysis_type}", response_model=ResponseEnvelope)
def run_analysis(analysis_type: str, payload: Dict[str, Any]):
    job_id = f"job-{analysis_type}-{uuid.uuid4().hex[:8]}"
    jobs_store[job_id] = {
        "id": job_id,
        "type": analysis_type,
        "status": "completed", # For instant execution mock backends
        "progress": 100,
        "message": "Newton-Raphson system converged.",
        "results": {
            "losses_mw": 14.24,
            "residual": 0.0000214,
            "busResults": [
                {"id": "BUS_1", "v_mag": 1.05, "v_ang": 0.0},
                {"id": "BUS_2", "v_mag": 0.985, "v_ang": -4.2},
                {"id": "BUS_3", "v_mag": 1.02, "v_ang": 1.5},
                {"id": "BUS_4", "v_mag": 0.978, "v_ang": -5.1}
            ],
            "lineResults": [
                {"id": "LINE_1", "p_flow": 48.5, "q_flow": 12.2},
                {"id": "LINE_2", "p_flow": 31.5, "q_flow": 8.1},
                {"id": "LINE_3", "p_flow": 12.4, "q_flow": 2.4},
                {"id": "LINE_4", "p_flow": 28.2, "q_flow": 5.8}
            ]
        }
    }
    return ResponseEnvelope(success=True, data={"job_id": job_id})

@app.get("/api/v1/analysis/{job_id}/status", response_model=ResponseEnvelope)
def get_job_status(job_id: str):
    if job_id in jobs_store:
        job = jobs_store[job_id]
        return ResponseEnvelope(
            success=True,
            data={
                "status": job["status"],
                "progress": job["progress"],
                "message": job["message"]
            }
        )
    return ResponseEnvelope(success=False, error="Job not found")

@app.get("/api/v1/analysis/{job_id}/results", response_model=ResponseEnvelope)
def get_job_results(job_id: str):
    if job_id in jobs_store:
        job = jobs_store[job_id]
        if job["status"] == "completed":
            return ResponseEnvelope(success=True, data=job["results"])
        return ResponseEnvelope(success=False, error="Simulation is still executing in Celery queue.")
    return ResponseEnvelope(success=False, error="Job not found")
