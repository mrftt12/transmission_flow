import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import type { Project, ProjectData } from '../models/grid.models';
import { GridStateService } from './grid-state.service';
import { ProjectService } from './project.service';

const PROJECT: Project = {
  id: 'GRID_SAVE_TEST',
  name: 'Save Test Grid',
  description: 'Persistence fixture',
  createdAt: '2026-01-01T00:00:00.000Z',
  updatedAt: '2026-01-01T00:00:00.000Z',
  data: {
    buses: [{
      id: 'BUS_1',
      name: 'Original Bus',
      x: 100,
      y: 120,
      base_kv: 115,
      type: 'slack',
    }],
    generators: [],
    loads: [],
    lines: [],
    transformers: [],
  },
};

function renamedData(name: string): ProjectData {
  return {
    ...PROJECT.data,
    buses: PROJECT.data.buses.map(bus => ({ ...bus, name })),
  };
}

describe('ProjectService network persistence', () => {
  let service: ProjectService;
  let http: HttpTestingController;
  let gridState: GridStateService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        ProjectService,
        GridStateService,
        provideHttpClient(),
        provideHttpClientTesting(),
      ],
    });
    service = TestBed.inject(ProjectService);
    http = TestBed.inject(HttpTestingController);
    gridState = TestBed.inject(GridStateService);

    const initialRequest = http.expectOne('/api/v1/projects');
    expect(initialRequest.request.method).toBe('GET');
    initialRequest.flush({ success: true, data: [PROJECT] });
  });

  afterEach(() => {
    http.verify();
  });

  it('keeps topology edits local and marks the active project dirty', () => {
    service.updateProjectData(renamedData('Changed Locally'));

    expect(service.activeProject()?.data.buses[0].name).toBe('Changed Locally');
    expect(service.hasUnsavedChanges()).toBe(true);
    http.expectNone(request => request.method === 'POST' && request.url === '/api/v1/projects');
  });

  it('posts the changed network and adopts the server-saved snapshot', async () => {
    service.updateProjectData(renamedData('Saved Bus'));

    const savePromise = service.saveActiveProject();
    expect(service.isSavingProject()).toBe(true);
    const request = http.expectOne('/api/v1/projects');
    expect(request.request.method).toBe('POST');
    expect(request.request.body.data.buses[0].name).toBe('Saved Bus');

    const savedProject: Project = {
      ...PROJECT,
      updatedAt: '2026-07-18T12:00:00.000Z',
      data: renamedData('Saved Bus'),
    };
    request.flush({ success: true, data: savedProject });

    await expect(savePromise).resolves.toEqual(savedProject);
    expect(service.isSavingProject()).toBe(false);
    expect(service.hasUnsavedChanges()).toBe(false);
    expect(service.lastSavedAt()).toBe(savedProject.updatedAt);
    expect(service.projectsList()[0].data.buses[0].name).toBe('Saved Bus');
    expect(service.activeProject()?.data.buses[0].name).toBe('Saved Bus');
  });

  it('does not send a save request when the network has not changed', async () => {
    await expect(service.saveActiveProject()).resolves.toEqual(service.activeProject());
    http.expectNone(request => request.method === 'POST' && request.url === '/api/v1/projects');
  });

  it('does not treat transient simulation output as an unsaved network edit', () => {
    gridState.applySimulationResults({
      losses_mw: 0.1,
      residual: 0.00001,
      busResults: [{ id: 'BUS_1', v_mag: 1.02, v_ang: -1.5 }],
      lineResults: [],
      transformerResults: [],
    });

    expect(service.hasUnsavedChanges()).toBe(false);
  });

  it('keeps unsaved state and exposes the server error when saving fails', async () => {
    service.updateProjectData(renamedData('Rejected Bus'));

    const savePromise = service.saveActiveProject();
    const request = http.expectOne('/api/v1/projects');
    request.flush({ success: false, error: 'Project rejected by server.' });

    await expect(savePromise).resolves.toBeNull();
    expect(service.hasUnsavedChanges()).toBe(true);
    expect(service.isSavingProject()).toBe(false);
    expect(service.saveError()).toBe('Project rejected by server.');
  });

  it('does not overwrite a newer local edit when an earlier save completes', async () => {
    service.updateProjectData(renamedData('First Edit'));
    const savePromise = service.saveActiveProject();
    const request = http.expectOne('/api/v1/projects');

    service.updateProjectData(renamedData('Newer Edit'));
    request.flush({
      success: true,
      data: {
        ...PROJECT,
        updatedAt: '2026-07-18T12:00:00.000Z',
        data: renamedData('First Edit'),
      },
    });
    await savePromise;

    expect(service.activeProject()?.data.buses[0].name).toBe('Newer Edit');
    expect(service.hasUnsavedChanges()).toBe(true);
  });

  it('normalizes missing equipment collections when selecting a saved project', () => {
    const incompleteProject = {
      ...PROJECT,
      id: 'INCOMPLETE_GRID',
      data: {
        buses: PROJECT.data.buses,
        generators: [],
        loads: [],
        lines: [],
      },
    } as unknown as Project;
    service.projectsList.set([incompleteProject]);

    expect(() => service.selectProject(incompleteProject.id)).not.toThrow();
    expect(service.activeProject()?.data.transformers).toEqual([]);
    expect(service.hasUnsavedChanges()).toBe(false);
  });
});
