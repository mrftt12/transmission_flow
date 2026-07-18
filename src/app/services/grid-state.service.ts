import { Injectable, computed, signal } from '@angular/core';
import {
  Bus,
  Generator,
  Load,
  Project,
  ProjectData,
  SimulationResult,
} from '../models/grid.models';

type ProjectMetadata = Omit<Project, 'data'>;

export interface GridNodeParameters {
  buses: readonly Bus[];
  generators: readonly Generator[];
  loads: readonly Load[];
}

function emptyGrid(): ProjectData {
  return {
    buses: [],
    generators: [],
    loads: [],
    lines: [],
    transformers: [],
  };
}

function normalizeGrid(data: ProjectData): ProjectData {
  return {
    buses: [...(data?.buses ?? [])],
    generators: [...(data?.generators ?? [])],
    loads: [...(data?.loads ?? [])],
    lines: [...(data?.lines ?? [])],
    transformers: [...(data?.transformers ?? [])],
  };
}

@Injectable({ providedIn: 'root' })
export class GridStateService {
  private readonly projectMetadataState = signal<ProjectMetadata | null>(null);
  private readonly topologyState = signal<ProjectData>(emptyGrid());
  private readonly simulationResultsState = signal<SimulationResult | null>(null);
  private readonly simulationLogsState = signal<string[]>([]);
  private readonly simulationRunningState = signal(false);

  readonly topology = this.topologyState.asReadonly();
  readonly buses = computed(() => this.topologyState().buses);
  readonly generators = computed(() => this.topologyState().generators);
  readonly loads = computed(() => this.topologyState().loads);
  readonly lines = computed(() => this.topologyState().lines);
  readonly transformers = computed(() => this.topologyState().transformers);
  readonly nodeParameters = computed<GridNodeParameters>(() => ({
    buses: this.buses(),
    generators: this.generators(),
    loads: this.loads(),
  }));

  readonly activeProject = computed<Project | null>(() => {
    const metadata = this.projectMetadataState();
    return metadata ? { ...metadata, data: this.topologyState() } : null;
  });

  readonly simulationResults = this.simulationResultsState.asReadonly();
  readonly simulationLogs = this.simulationLogsState.asReadonly();
  readonly isSimulating = this.simulationRunningState.asReadonly();

  setActiveProject(project: Project | null): void {
    if (!project) {
      this.projectMetadataState.set(null);
      this.topologyState.set(emptyGrid());
      this.resetSimulation();
      return;
    }

    const { data, ...metadata } = project;
    this.projectMetadataState.set(metadata);
    this.topologyState.set(normalizeGrid(data));
    this.resetSimulation();
  }

  replaceTopology(data: ProjectData, updatedAt = new Date().toISOString()): void {
    this.topologyState.set(normalizeGrid(data));
    this.projectMetadataState.update(metadata =>
      metadata ? { ...metadata, updatedAt } : metadata,
    );
    this.clearSimulationResults();
  }

  updateBus(id: string, changes: Partial<Omit<Bus, 'id'>>): boolean {
    return this.updateNode('buses', id, changes);
  }

  updateGenerator(id: string, changes: Partial<Omit<Generator, 'id'>>): boolean {
    return this.updateNode('generators', id, changes);
  }

  updateLoad(id: string, changes: Partial<Omit<Load, 'id'>>): boolean {
    return this.updateNode('loads', id, changes);
  }

  beginSimulation(initialLogs: string[] = []): void {
    this.simulationRunningState.set(true);
    this.simulationResultsState.set(null);
    this.simulationLogsState.set([...initialLogs]);
  }

  setSimulationLogs(logs: string[]): void {
    this.simulationLogsState.set([...logs]);
  }

  appendSimulationLogs(...logs: string[]): void {
    if (logs.length === 0) return;
    this.simulationLogsState.update(current => [...current, ...logs]);
  }

  setSimulationRunning(isRunning: boolean): void {
    this.simulationRunningState.set(isRunning);
  }

  applySimulationResults(results: SimulationResult): void {
    const busResults = new Map(results.busResults.map(result => [result.id, result]));
    const lineResults = new Map((results.lineResults ?? []).map(result => [result.id, result]));
    const transformerResults = new Map(
      (results.transformerResults ?? []).map(result => [result.id, result]),
    );

    this.topologyState.update(topology => ({
      ...topology,
      buses: topology.buses.map(bus => {
        const result = busResults.get(bus.id);
        return result
          ? {
              ...bus,
              v_mag: result.v_mag,
              v_ang: result.v_ang,
              sc_ka: result.sc_ka,
              sc_mva: result.sc_mva,
              vm_a: result.vm_a,
              vm_b: result.vm_b,
              vm_c: result.vm_c,
              va_a: result.va_a,
              va_b: result.va_b,
              va_c: result.va_c,
              imbalance_percent: result.imbalance_percent,
            }
          : {
              ...bus,
              v_mag: undefined,
              v_ang: undefined,
              sc_ka: undefined,
              sc_mva: undefined,
              vm_a: undefined,
              vm_b: undefined,
              vm_c: undefined,
              va_a: undefined,
              va_b: undefined,
              va_c: undefined,
              imbalance_percent: undefined,
            };
      }),
      lines: topology.lines.map(line => {
        const result = lineResults.get(line.id);
        return result
          ? {
              ...line,
              solved_p_flow: result.p_flow,
              solved_q_flow: result.q_flow,
              solved_loading_percent: Number.isFinite(result.loading_percent)
                ? result.loading_percent
                : undefined,
            }
          : {
              ...line,
              solved_p_flow: undefined,
              solved_q_flow: undefined,
              solved_loading_percent: undefined,
            };
      }),
      transformers: topology.transformers.map(transformer => {
        const result = transformerResults.get(transformer.id);
        return result
          ? {
              ...transformer,
              solved_p_flow: result.p_flow,
              solved_q_flow: result.q_flow,
              solved_loading_percent: Number.isFinite(result.loading_percent)
                ? result.loading_percent
                : undefined,
            }
          : {
              ...transformer,
              solved_p_flow: undefined,
              solved_q_flow: undefined,
              solved_loading_percent: undefined,
            };
      }),
    }));

    this.simulationResultsState.set(results);
    this.simulationRunningState.set(false);
  }

  resetSimulation(): void {
    this.simulationRunningState.set(false);
    this.simulationResultsState.set(null);
    this.simulationLogsState.set([]);
  }

  private clearSimulationResults(): void {
    this.simulationResultsState.set(null);
  }

  private updateNode<
    K extends 'buses' | 'generators' | 'loads',
    T extends ProjectData[K][number],
  >(collection: K, id: string, changes: Partial<Omit<T, 'id'>>): boolean {
    const nodes = this.topologyState()[collection] as T[];
    if (!nodes.some(node => node.id === id)) return false;

    this.topologyState.update(topology => ({
      ...topology,
      [collection]: nodes.map(node =>
        node.id === id ? { ...node, ...changes, id: node.id } : node,
      ),
    }));
    this.projectMetadataState.update(metadata =>
      metadata ? { ...metadata, updatedAt: new Date().toISOString() } : metadata,
    );
    this.clearSimulationResults();
    return true;
  }
}
