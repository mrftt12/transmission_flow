import { GridStateService } from './grid-state.service';
import type { Project, SimulationResult } from '../models/grid.models';

function createProject(): Project {
  return {
    id: 'GRID_1',
    name: 'Test Grid',
    description: 'Signal store fixture',
    createdAt: '2026-01-01T00:00:00.000Z',
    updatedAt: '2026-01-01T00:00:00.000Z',
    data: {
      buses: [
        {
          id: 'BUS_1',
          name: 'Slack Bus',
          x: 10,
          y: 20,
          base_kv: 115,
          type: 'slack',
        },
        {
          id: 'BUS_2',
          name: 'Load Bus',
          x: 30,
          y: 40,
          base_kv: 115,
          type: 'pq',
        },
      ],
      generators: [
        {
          id: 'GEN_1',
          bus_id: 'BUS_1',
          name: 'Generator',
          p_mw: 50,
          q_mvar: 10,
          v_set_pu: 1.02,
        },
      ],
      loads: [
        {
          id: 'LOAD_1',
          bus_id: 'BUS_2',
          name: 'Load',
          p_mw: 45,
          q_mvar: 8,
        },
      ],
      lines: [
        {
          id: 'LINE_1',
          from_bus: 'BUS_1',
          to_bus: 'BUS_2',
          name: 'Line',
          r_pu: 0.01,
          x_pu: 0.03,
          length_km: 5,
        },
      ],
      transformers: [
        {
          id: 'TX_1',
          from_bus: 'BUS_1',
          to_bus: 'BUS_2',
          name: 'Transformer',
          r_pu: 0.01,
          x_pu: 0.04,
          tap: 1,
        },
      ],
    },
  };
}

function createResults(): SimulationResult {
  return {
    losses_mw: 1.25,
    residual: 0.00001,
    busResults: [
      { id: 'BUS_1', v_mag: 1.01, v_ang: 0 },
      {
        id: 'BUS_2',
        v_mag: 0.98,
        v_ang: -2.5,
        vm_a: 0.99,
        vm_b: 0.98,
        vm_c: 0.97,
        imbalance_percent: 1.5,
      },
    ],
    lineResults: [{ id: 'LINE_1', p_flow: 42, q_flow: 7, loading_percent: 83.5 }],
    transformerResults: [{ id: 'TX_1', p_flow: 41, q_flow: 6, loading_percent: 67.25 }],
  };
}

describe('GridStateService', () => {
  let state: GridStateService;

  beforeEach(() => {
    state = new GridStateService();
  });

  it('loads topology and node parameter selectors from the active project', () => {
    state.setActiveProject(createProject());

    expect(state.activeProject()?.id).toBe('GRID_1');
    expect(state.buses().map(bus => bus.id)).toEqual(['BUS_1', 'BUS_2']);
    expect(state.lines()[0].id).toBe('LINE_1');
    expect(state.nodeParameters().generators[0].p_mw).toBe(50);
    expect(state.nodeParameters().loads[0].p_mw).toBe(45);
  });

  it('updates node parameters immutably and preserves node identity', () => {
    state.setActiveProject(createProject());
    const originalTopology = state.topology();

    expect(state.updateBus('BUS_2', { base_kv: 230, name: 'Updated Bus' })).toBe(true);
    expect(state.updateGenerator('GEN_1', { p_mw: 75 })).toBe(true);
    expect(state.updateLoad('MISSING', { p_mw: 10 })).toBe(false);

    expect(state.topology()).not.toBe(originalTopology);
    expect(state.buses()[1]).toMatchObject({
      id: 'BUS_2',
      base_kv: 230,
      name: 'Updated Bus',
    });
    expect(state.generators()[0].p_mw).toBe(75);
  });

  it('tracks simulation lifecycle and applies results to the shared topology', () => {
    state.setActiveProject(createProject());
    state.beginSimulation(['Preparing model']);

    expect(state.isSimulating()).toBe(true);
    expect(state.simulationLogs()).toEqual(['Preparing model']);

    const results = createResults();
    state.applySimulationResults(results);
    state.appendSimulationLogs('Simulation complete');

    expect(state.isSimulating()).toBe(false);
    expect(state.simulationResults()).toBe(results);
    expect(state.buses()[1]).toMatchObject({
      v_mag: 0.98,
      vm_a: 0.99,
      imbalance_percent: 1.5,
    });
    expect(state.lines()[0]).toMatchObject({
      solved_p_flow: 42,
      solved_q_flow: 7,
      solved_loading_percent: 83.5,
    });
    expect(state.transformers()[0]).toMatchObject({
      solved_p_flow: 41,
      solved_q_flow: 6,
      solved_loading_percent: 67.25,
    });
    expect(state.simulationLogs()).toContain('Simulation complete');
  });

  it('omits non-finite loading telemetry instead of converting it to zero', () => {
    state.setActiveProject(createProject());
    const results = createResults();
    results.lineResults = [{ id: 'LINE_1', p_flow: 42, q_flow: 7, loading_percent: Number.NaN }];

    state.applySimulationResults(results);

    expect(state.lines()[0].solved_loading_percent).toBeUndefined();
  });

  it('clears stale equipment telemetry when a later result omits that branch', () => {
    state.setActiveProject(createProject());
    state.applySimulationResults(createResults());

    state.applySimulationResults({
      losses_mw: 0.5,
      residual: 0.00001,
      busResults: [{ id: 'BUS_1', v_mag: 1, v_ang: 0 }],
      lineResults: [],
      transformerResults: [],
    });

    expect(state.lines()[0]).toMatchObject({
      solved_p_flow: undefined,
      solved_q_flow: undefined,
      solved_loading_percent: undefined,
    });
    expect(state.transformers()[0]).toMatchObject({
      solved_p_flow: undefined,
      solved_q_flow: undefined,
      solved_loading_percent: undefined,
    });
  });

  it('clears stale simulation state when the active project changes', () => {
    state.setActiveProject(createProject());
    state.applySimulationResults(createResults());

    state.setActiveProject({ ...createProject(), id: 'GRID_2', name: 'Second Grid' });

    expect(state.activeProject()?.id).toBe('GRID_2');
    expect(state.simulationResults()).toBeNull();
    expect(state.simulationLogs()).toEqual([]);
    expect(state.isSimulating()).toBe(false);
  });
});
