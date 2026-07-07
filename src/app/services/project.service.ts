import { Injectable, signal, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';

export interface Bus {
  id: string;
  name: string;
  x: number;
  y: number;
  base_kv: number;
  type: 'slack' | 'pq' | 'pv';
  v_mag?: number; // Solved or current voltage in p.u.
  v_ang?: number; // Solved or current angle in degrees
  lat?: number;
  lng?: number;
  substation_id?: string;
  substation_name?: string;
  sc_ka?: number;
  sc_mva?: number;
}

export interface Generator {
  id: string;
  bus_id: string;
  name: string;
  p_mw: number;
  q_mvar: number;
  v_set_pu: number;
}

export interface Load {
  id: string;
  bus_id: string;
  name: string;
  p_mw: number;
  q_mvar: number;
}

export interface Line {
  id: string;
  from_bus: string;
  to_bus: string;
  name: string;
  r_pu: number;
  x_pu: number;
  length_km: number;
  solved_p_flow?: number; // Solved flow in MW
  solved_q_flow?: number; // Solved flow in MVAR
}

export interface Transformer {
  id: string;
  from_bus: string;
  to_bus: string;
  name: string;
  r_pu: number;
  x_pu: number;
  tap: number;
  solved_p_flow?: number;
  solved_q_flow?: number;
}

export interface ProjectData {
  buses: Bus[];
  generators: Generator[];
  loads: Load[];
  lines: Line[];
  transformers: Transformer[];
}

export interface Project {
  id: string;
  name: string;
  description: string;
  updatedAt: string;
  createdAt: string;
  data: ProjectData;
}

export interface GenericResponse<T> {
  success: boolean;
  data?: T;
  error?: string;
}

export interface SimulationResult {
  losses_mw: number;
  residual: number;
  busResults: { id: string; v_mag: number; v_ang: number; sc_ka?: number; sc_mva?: number }[];
  lineResults?: { id: string; p_flow: number; q_flow: number }[];
  transformerResults?: { id: string; p_flow: number; q_flow: number }[];
}

export interface JobStatusResponse {
  status: 'queued' | 'running' | 'completed' | 'failed';
  progress: number;
  message: string;
  logs?: string[];
}

@Injectable({
  providedIn: 'root'
})
export class ProjectService {
  private http = inject(HttpClient);

  // Active loaded project
  activeProject = signal<Project | null>(null);
  projectsList = signal<Project[]>([]);
  isLoadingProjects = signal<boolean>(false);
  isSimulating = signal<boolean>(false);
  simResults = signal<SimulationResult | null>(null);
  simLogs = signal<string[]>([]);

  constructor() {
    this.loadInitialProjects();
  }

  loadInitialProjects() {
    this.isLoadingProjects.set(true);
    this.http.get<GenericResponse<Project[]>>('/api/v1/projects').subscribe({
      next: (res) => {
        if (res.success && res.data) {
          this.projectsList.set(res.data);
          if (res.data.length > 0 && !this.activeProject()) {
            this.activeProject.set(res.data[0]);
          }
        }
        this.isLoadingProjects.set(false);
      },
      error: () => {
        this.isLoadingProjects.set(false);
      }
    });
  }

  selectProject(projectId: string) {
    const project = this.projectsList().find(p => p.id === projectId);
    if (project) {
      this.activeProject.set(project);
      this.simResults.set(null);
      this.simLogs.set([]);
    }
  }

  createProject(name: string, description: string) {
    const newProj: Partial<Project> = {
      name,
      description,
      data: {
        buses: [
          { id: 'BUS_1', name: 'Slack Bus 1', x: 200, y: 150, base_kv: 115, type: 'slack', v_mag: 1.05, v_ang: 0 },
          { id: 'BUS_2', name: 'Load Bus 2', x: 200, y: 350, base_kv: 115, type: 'pq', v_mag: 1.0, v_ang: 0 },
          { id: 'BUS_3', name: 'PV Gen Bus 3', x: 500, y: 150, base_kv: 115, type: 'pv', v_mag: 1.02, v_ang: 0 },
          { id: 'BUS_4', name: 'Load Bus 4', x: 500, y: 350, base_kv: 115, type: 'pq', v_mag: 1.0, v_ang: 0 }
        ],
        generators: [
          { id: 'GEN_1', bus_id: 'BUS_1', name: 'Hydro Gen G1', p_mw: 80, q_mvar: 25, v_set_pu: 1.05 },
          { id: 'GEN_2', bus_id: 'BUS_3', name: 'Thermal Gen G2', p_mw: 120, q_mvar: 40, v_set_pu: 1.02 }
        ],
        loads: [
          { id: 'LOAD_1', bus_id: 'BUS_2', name: 'Substation Load A', p_mw: 90, q_mvar: 30 },
          { id: 'LOAD_2', bus_id: 'BUS_4', name: 'Industrial Load B', p_mw: 100, q_mvar: 45 }
        ],
        lines: [
          { id: 'LINE_1', from_bus: 'BUS_1', to_bus: 'BUS_2', name: 'Main Line L1', r_pu: 0.02, x_pu: 0.06, length_km: 15 },
          { id: 'LINE_2', from_bus: 'BUS_1', to_bus: 'BUS_3', name: 'Intertie L2', r_pu: 0.01, x_pu: 0.04, length_km: 10 },
          { id: 'LINE_3', from_bus: 'BUS_2', to_bus: 'BUS_4', name: 'Distribution L3', r_pu: 0.03, x_pu: 0.09, length_km: 25 },
          { id: 'LINE_4', from_bus: 'BUS_3', to_bus: 'BUS_4', name: 'Backup Tie L4', r_pu: 0.015, x_pu: 0.05, length_km: 12 }
        ],
        transformers: []
      }
    };

    this.http.post<GenericResponse<Project>>('/api/v1/projects', newProj).subscribe({
      next: (res) => {
        if (res.success && res.data) {
          this.projectsList.update(list => [res.data as Project, ...list]);
          this.activeProject.set(res.data);
        }
      }
    });
  }

  saveActiveProject() {
    const active = this.activeProject();
    if (!active) return;

    this.http.post<GenericResponse<Project>>('/api/v1/projects', active).subscribe({
      next: (res) => {
        if (res.success && res.data) {
          this.projectsList.update(list => list.map(p => p.id === active.id ? res.data as Project : p));
        }
      }
    });
  }

  deleteProject(projectId: string) {
    this.http.delete<GenericResponse<void>>(`/api/v1/projects?id=${projectId}`).subscribe({
      next: (res) => {
        if (res.success) {
          this.projectsList.update(list => list.filter(p => p.id !== projectId));
          if (this.activeProject()?.id === projectId) {
            const remaining = this.projectsList();
            this.activeProject.set(remaining.length > 0 ? remaining[0] : null);
          }
        }
      }
    });
  }

  updateProjectData(data: ProjectData, save = true) {
    const active = this.activeProject();
    if (!active) return;
    const updated = { ...active, data, updatedAt: new Date().toISOString() };
    this.activeProject.set(updated);
    if (save) {
      this.saveActiveProject();
    }
  }

  // Triggering simulations asynchronously
  runAnalysis(type: 'powerflow' | 'opf' | 'short-circuit' | 'contingency', params: Record<string, number> = {}) {
    const active = this.activeProject();
    if (!active) return;

    this.isSimulating.set(true);
    this.simLogs.set([`[INFO] Packaging power grid model...`, `[INFO] Sending grid configuration to API server...`]);

    const endpoint = `/api/v1/analysis/${type}`;
    const payload = {
      project_id: active.id,
      data: active.data,
      params
    };

    this.http.post<GenericResponse<{ job_id: string }>>(endpoint, payload).subscribe({
      next: (res) => {
        if (res.success && res.data?.job_id) {
          const jobId = res.data.job_id;
          this.simLogs.update(logs => [...logs, `[TASK] Simulation job created on server. ID: ${jobId}`, `[TASK] Polling job execution queue...`]);
          this.pollJobStatus(jobId);
        } else {
          this.isSimulating.set(false);
          this.simLogs.update(logs => [...logs, `[ERROR] Server rejected job configuration: ${res.error || 'Unknown'}`]);
        }
      },
      error: (err: Error) => {
        this.isSimulating.set(false);
        this.simLogs.update(logs => [...logs, `[ERROR] Connection failed: ${err.message}`]);
      }
    });
  }

  private pollJobStatus(jobId: string) {
    let attempts = 0;
    const maxAttempts = 20;

    const pollInterval = setInterval(() => {
      attempts++;
      this.http.get<GenericResponse<JobStatusResponse>>(`/api/v1/analysis/${jobId}/status`).subscribe({
        next: (statusRes) => {
          if (statusRes.success && statusRes.data) {
            const status = statusRes.data.status;
            const message = statusRes.data.message || '';
            const logsList = statusRes.data.logs || [];

            if (logsList && logsList.length > 0) {
              this.simLogs.set(logsList);
            } else if (message) {
              this.simLogs.update(logs => [...logs, `[TASK] ${message}`]);
            }

            if (status === 'completed') {
              clearInterval(pollInterval);
              if (!logsList || logsList.length === 0) {
                this.simLogs.update(logs => [...logs, `[INFO] Solver converged successfully in ${attempts * 0.5} seconds.`, `[DATA] Downloading simulation results...`]);
              } else {
                this.simLogs.update(logs => [...logs, `[DATA] Downloading simulation results...`]);
              }
              this.retrieveJobResults(jobId);
            } else if (status === 'failed') {
              clearInterval(pollInterval);
              this.isSimulating.set(false);
              this.simLogs.update(logs => [...logs, `[ERROR] Solver encountered a singular matrix or failed to converge.`]);
            }
          }

          if (attempts >= maxAttempts) {
            clearInterval(pollInterval);
            this.isSimulating.set(false);
            this.simLogs.update(logs => [...logs, `[ERROR] Simulation timed out. Please check grid connections.`]);
          }
        },
        error: () => {
          clearInterval(pollInterval);
          this.isSimulating.set(false);
          this.simLogs.update(logs => [...logs, `[ERROR] Lost connection during job status polling.`]);
        }
      });
    }, 1000);
  }

  private retrieveJobResults(jobId: string) {
    this.http.get<GenericResponse<SimulationResult>>(`/api/v1/analysis/${jobId}/results`).subscribe({
      next: (res) => {
        this.isSimulating.set(false);
        if (res.success && res.data) {
          const results = res.data;
          this.simResults.set(results);
          this.simLogs.update(logs => [...logs, `[INFO] Power flow resolved. Total Grid Loss: ${results.losses_mw.toFixed(2)} MW.`, `[INFO] Results updated in editor workspace.`]);

          // Apply calculated voltages/flows to active project
          const active = this.activeProject();
          if (active && results.busResults) {
            const updatedBuses = active.data.buses.map(bus => {
              const matchedResult = results.busResults.find(r => r.id === bus.id);
              if (matchedResult) {
                return {
                  ...bus,
                  v_mag: matchedResult.v_mag,
                  v_ang: matchedResult.v_ang,
                  sc_ka: matchedResult.sc_ka,
                  sc_mva: matchedResult.sc_mva
                };
              }
              return bus;
            });

            const updatedLines = active.data.lines.map(line => {
              const matchedResult = results.lineResults?.find(r => r.id === line.id);
              if (matchedResult) {
                return {
                  ...line,
                  solved_p_flow: matchedResult.p_flow,
                  solved_q_flow: matchedResult.q_flow
                };
              }
              return line;
            });

            const updatedTransformers = active.data.transformers.map(transformer => {
              const matchedResult = results.transformerResults?.find(r => r.id === transformer.id);
              if (matchedResult) {
                return {
                  ...transformer,
                  solved_p_flow: matchedResult.p_flow,
                  solved_q_flow: matchedResult.q_flow
                };
              }
              return transformer;
            });

            this.activeProject.set({
              ...active,
              data: {
                ...active.data,
                buses: updatedBuses,
                lines: updatedLines,
                transformers: updatedTransformers
              }
            });
          }
        }
      },
      error: () => {
        this.isSimulating.set(false);
        this.simLogs.update(logs => [...logs, `[ERROR] Failed to fetch solver results from endpoint.`]);
      }
    });
  }
}
