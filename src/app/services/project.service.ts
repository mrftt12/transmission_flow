import { Injectable, computed, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { GridStateService } from './grid-state.service';
import type { Project, ProjectData, SimulationResult } from '../models/grid.models';

export type {
  Bus,
  Generator,
  Line,
  Load,
  Project,
  ProjectData,
  SimulationResult,
  Transformer,
} from '../models/grid.models';

export interface GenericResponse<T> {
  success: boolean;
  data?: T;
  error?: string;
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
  private gridState = inject(GridStateService);

  readonly activeProject = this.gridState.activeProject;
  readonly isSimulating = this.gridState.isSimulating;
  readonly simResults = this.gridState.simulationResults;
  readonly simLogs = this.gridState.simulationLogs;
  readonly projectsList = signal<Project[]>([]);
  readonly isLoadingProjects = signal(false);
  readonly isSavingProject = signal(false);
  readonly saveError = signal<string | null>(null);
  readonly lastSavedAt = signal<string | null>(null);
  private readonly savedProjectSnapshot = signal<{ id: string; data: string } | null>(null);
  readonly hasUnsavedChanges = computed(() => {
    const active = this.activeProject();
    const saved = this.savedProjectSnapshot();
    return !!active && (!saved || saved.id !== active.id || saved.data !== this.serializeProjectData(active.data));
  });
  private pendingSave: Promise<Project | null> | null = null;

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
            this.activateSavedProject(res.data[0]);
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
      this.activateSavedProject(project);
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
          this.activateSavedProject(res.data);
        }
      }
    });
  }

  saveActiveProject(): Promise<Project | null> {
    if (this.pendingSave) return this.pendingSave;

    const active = this.activeProject();
    if (!active || !this.hasUnsavedChanges()) return Promise.resolve(active);

    const payload: Project = {
      ...active,
      data: this.createPersistedProjectData(active.data),
    };
    const payloadData = this.serializeProjectData(payload.data);

    this.isSavingProject.set(true);
    this.saveError.set(null);
    this.pendingSave = this.persistProject(payload, payloadData);
    return this.pendingSave;
  }

  deleteProject(projectId: string) {
    this.http.delete<GenericResponse<void>>(`/api/v1/projects?id=${projectId}`).subscribe({
      next: (res) => {
        if (res.success) {
          this.projectsList.update(list => list.filter(p => p.id !== projectId));
          if (this.activeProject()?.id === projectId) {
            const remaining = this.projectsList();
            if (remaining.length > 0) {
              this.activateSavedProject(remaining[0]);
            } else {
              this.gridState.setActiveProject(null);
              this.savedProjectSnapshot.set(null);
            }
          }
        }
      }
    });
  }

  updateProjectData(data: ProjectData, save = false) {
    const active = this.activeProject();
    if (!active) return;
    this.gridState.replaceTopology(data);
    if (save) {
      void this.saveActiveProject();
    }
  }

  private async persistProject(payload: Project, payloadData: string): Promise<Project | null> {
    try {
      const res = await firstValueFrom(
        this.http.post<GenericResponse<Project>>('/api/v1/projects', payload),
      );
      if (!res.success || !res.data) {
        throw new Error(res.error || 'The project could not be saved.');
      }

      const savedProject = res.data;
      this.projectsList.update(list =>
        list.map(project => project.id === payload.id ? savedProject : project),
      );
      this.savedProjectSnapshot.set({
        id: savedProject.id,
        data: this.serializeProjectData(savedProject.data),
      });
      this.lastSavedAt.set(savedProject.updatedAt || new Date().toISOString());

      const current = this.activeProject();
      if (current?.id === payload.id && this.serializeProjectData(current.data) === payloadData) {
        this.gridState.setActiveProject(savedProject);
      }
      return savedProject;
    } catch (error) {
      this.saveError.set(this.formatSaveError(error));
      return null;
    } finally {
      this.isSavingProject.set(false);
      this.pendingSave = null;
    }
  }

  private activateSavedProject(project: Project): void {
    this.gridState.setActiveProject(project);
    this.savedProjectSnapshot.set({
      id: project.id,
      data: this.serializeProjectData(project.data),
    });
    this.lastSavedAt.set(project.updatedAt || null);
    this.saveError.set(null);
  }

  private serializeProjectData(data: ProjectData): string {
    return JSON.stringify(this.createPersistedProjectData(data));
  }

  private createPersistedProjectData(data: ProjectData): ProjectData {
    const networkState = this.cloneProjectData(data);
    for (const bus of networkState.buses) {
      delete bus.v_mag;
      delete bus.v_ang;
      delete bus.sc_ka;
      delete bus.sc_mva;
      delete bus.vm_a;
      delete bus.vm_b;
      delete bus.vm_c;
      delete bus.va_a;
      delete bus.va_b;
      delete bus.va_c;
      delete bus.imbalance_percent;
    }
    for (const line of networkState.lines) {
      delete line.solved_p_flow;
      delete line.solved_q_flow;
      delete line.solved_loading_percent;
    }
    for (const transformer of networkState.transformers) {
      delete transformer.solved_p_flow;
      delete transformer.solved_q_flow;
      delete transformer.solved_loading_percent;
    }
    return networkState;
  }

  private cloneProjectData(data: ProjectData): ProjectData {
    const cloned = JSON.parse(JSON.stringify(data ?? {})) as Partial<ProjectData>;
    return {
      buses: cloned.buses ?? [],
      generators: cloned.generators ?? [],
      loads: cloned.loads ?? [],
      lines: cloned.lines ?? [],
      transformers: cloned.transformers ?? [],
    };
  }

  private formatSaveError(error: unknown): string {
    if (error instanceof Error && error.message) return error.message;
    return 'Unable to save the network state.';
  }

  // Triggering simulations asynchronously
  runAnalysis(type: 'powerflow' | 'opf' | 'short-circuit' | 'contingency' | 'threephase-powerflow', params: Record<string, number> = {}) {
    const active = this.activeProject();
    if (!active) return;

    this.gridState.beginSimulation([
      `[INFO] Packaging power grid model...`,
      `[INFO] Sending grid configuration to API server...`,
    ]);

    const endpoint = `/api/v1/analysis/${type}`;
    const payload = {
      project_id: active.id,
      data: active.data,
      params
    };

    this.http.post<GenericResponse<{ job_id: string }>>(endpoint, payload).subscribe({
      next: (res) => {
        if (this.activeProject()?.id !== active.id) return;

        if (res.success && res.data?.job_id) {
          const jobId = res.data.job_id;
          this.gridState.appendSimulationLogs(
            `[TASK] Simulation job created on server. ID: ${jobId}`,
            `[TASK] Polling job execution queue...`,
          );
          this.pollJobStatus(jobId, active.id);
        } else {
          this.gridState.setSimulationRunning(false);
          this.gridState.appendSimulationLogs(
            `[ERROR] Server rejected job configuration: ${res.error || 'Unknown'}`,
          );
        }
      },
      error: (err: Error) => {
        if (this.activeProject()?.id !== active.id) return;

        this.gridState.setSimulationRunning(false);
        this.gridState.appendSimulationLogs(`[ERROR] Connection failed: ${err.message}`);
      }
    });
  }

  private pollJobStatus(jobId: string, projectId: string) {
    let attempts = 0;
    const maxAttempts = 20;

    const pollInterval = setInterval(() => {
      if (this.activeProject()?.id !== projectId) {
        clearInterval(pollInterval);
        return;
      }

      attempts++;
      this.http.get<GenericResponse<JobStatusResponse>>(`/api/v1/analysis/${jobId}/status`).subscribe({
        next: (statusRes) => {
          if (this.activeProject()?.id !== projectId) {
            clearInterval(pollInterval);
            return;
          }

          if (statusRes.success && statusRes.data) {
            const status = statusRes.data.status;
            const message = statusRes.data.message || '';
            const logsList = statusRes.data.logs || [];

            if (logsList && logsList.length > 0) {
              this.gridState.setSimulationLogs(logsList);
            } else if (message) {
              this.gridState.appendSimulationLogs(`[TASK] ${message}`);
            }

            if (status === 'completed') {
              clearInterval(pollInterval);
              if (!logsList || logsList.length === 0) {
                this.gridState.appendSimulationLogs(
                  `[INFO] Solver converged successfully in ${attempts * 0.5} seconds.`,
                  `[DATA] Downloading simulation results...`,
                );
              } else {
                this.gridState.appendSimulationLogs(`[DATA] Downloading simulation results...`);
              }
              this.retrieveJobResults(jobId, projectId);
              return;
            } else if (status === 'failed') {
              clearInterval(pollInterval);
              this.gridState.setSimulationRunning(false);
              this.gridState.appendSimulationLogs(
                `[ERROR] Solver encountered a singular matrix or failed to converge.`,
              );
              return;
            }
          }

          if (attempts >= maxAttempts) {
            clearInterval(pollInterval);
            this.gridState.setSimulationRunning(false);
            this.gridState.appendSimulationLogs(
              `[ERROR] Simulation timed out. Please check grid connections.`,
            );
          }
        },
        error: () => {
          clearInterval(pollInterval);
          if (this.activeProject()?.id !== projectId) return;

          this.gridState.setSimulationRunning(false);
          this.gridState.appendSimulationLogs(
            `[ERROR] Lost connection during job status polling.`,
          );
        }
      });
    }, 1000);
  }

  private retrieveJobResults(jobId: string, projectId: string) {
    this.http.get<GenericResponse<SimulationResult>>(`/api/v1/analysis/${jobId}/results`).subscribe({
      next: (res) => {
        if (this.activeProject()?.id !== projectId) return;

        if (res.success && res.data) {
          const results = res.data;
          this.gridState.applySimulationResults(results);
          this.gridState.appendSimulationLogs(
            `[INFO] Power flow resolved. Total Grid Loss: ${results.losses_mw.toFixed(2)} MW.`,
            `[INFO] Results updated in editor workspace.`,
          );
        } else {
          this.gridState.setSimulationRunning(false);
        }
      },
      error: () => {
        if (this.activeProject()?.id !== projectId) return;

        this.gridState.setSimulationRunning(false);
        this.gridState.appendSimulationLogs(
          `[ERROR] Failed to fetch solver results from endpoint.`,
        );
      }
    });
  }
}
