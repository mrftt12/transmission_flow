import { signal, type WritableSignal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { AuthService } from '../../services/auth.service';
import { GridStateService } from '../../services/grid-state.service';
import { ProjectService } from '../../services/project.service';
import { Theme } from '../../services/theme';
import type { Bus, Line, Project, SimulationResult, Transformer } from '../../models/grid.models';
import { EditorComponent } from './editor';
import { heatmapColor } from './heatmap.utils';

const TEST_PROJECT: Project = {
  id: 'GRID_1',
  name: 'Test Grid',
  description: 'Editor fixture',
  createdAt: '2026-01-01T00:00:00.000Z',
  updatedAt: '2026-01-01T00:00:00.000Z',
  data: {
    buses: [
      {
        id: 'BUS_1',
        name: 'Test Bus',
        x: 200,
        y: 150,
        base_kv: 115,
        type: 'slack',
      },
    ],
    generators: [],
    loads: [],
    lines: [],
    transformers: [],
  },
};

function makeBuses(count: number, baseKv: number | ((index: number) => number) = 12.47): Bus[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `BUS_${index + 1}`,
    name: `Bus ${index + 1}`,
    x: 80 + (index % 10) * 70,
    y: 80 + Math.floor(index / 10) * 60,
    base_kv: typeof baseKv === 'function' ? baseKv(index) : baseKv,
    type: index === 0 ? 'slack' : 'pq',
  }));
}

function makeProject(
  id: string,
  name: string,
  buses: Bus[],
  lines: Line[] = [],
  transformers: Transformer[] = [],
): Project {
  return {
    id,
    name,
    description: 'Editor fixture',
    createdAt: '2026-01-01T00:00:00.000Z',
    updatedAt: '2026-01-01T00:00:00.000Z',
    data: {
      buses,
      generators: [],
      loads: [],
      lines,
      transformers,
    },
  };
}

function makeGeoBuses(): Bus[] {
  return [
    { id: 'BUS_A', name: 'Bus A', x: 100, y: 300, lat: 0, lng: 0, base_kv: 115, type: 'slack' },
    { id: 'BUS_B', name: 'Bus B', x: 200, y: 200, lat: 10, lng: 10, base_kv: 115, type: 'pq' },
    { id: 'BUS_C', name: 'Bus C', x: 100, y: 200, lat: 10, lng: 0, base_kv: 115, type: 'pq' },
    { id: 'BUS_D', name: 'Bus D', x: 200, y: 300, lat: 0, lng: 10, base_kv: 115, type: 'pq' },
  ];
}

function makeLine(id: string, coordinates?: Line['coordinates']): Line {
  return {
    id,
    from_bus: 'BUS_A',
    to_bus: 'BUS_B',
    name: id,
    r_pu: 0.01,
    x_pu: 0.03,
    length_km: 1,
    coordinates,
  };
}

describe('EditorComponent SLD rendering', () => {
  let gridState: GridStateService;
  let themeSignal: WritableSignal<'dark' | 'light'>;
  let projectDirtySignal: WritableSignal<boolean>;
  let projectSavingSignal: WritableSignal<boolean>;
  let projectSaveErrorSignal: WritableSignal<string | null>;
  let saveActiveProjectMock: ReturnType<typeof vi.fn>;

  beforeEach(async () => {
    gridState = new GridStateService();
    gridState.setActiveProject(TEST_PROJECT);
    themeSignal = signal<'dark' | 'light'>('dark');
    projectDirtySignal = signal(false);
    projectSavingSignal = signal(false);
    projectSaveErrorSignal = signal<string | null>(null);
    saveActiveProjectMock = vi.fn().mockResolvedValue(TEST_PROJECT);

    await TestBed.configureTestingModule({
      imports: [EditorComponent],
      providers: [
        provideRouter([]),
        { provide: GridStateService, useValue: gridState },
        {
          provide: AuthService,
          useValue: {
            isAuthenticated: signal(true),
            user: signal({ id: '1', email: 'test@example.com', name: 'Test User', role: 'Engineer' }),
          },
        },
        {
          provide: ProjectService,
          useValue: {
            updateProjectData: vi.fn(),
            saveActiveProject: saveActiveProjectMock,
            hasUnsavedChanges: projectDirtySignal,
            isSavingProject: projectSavingSignal,
            saveError: projectSaveErrorSignal,
            runAnalysis: vi.fn(),
          },
        },
        {
          provide: Theme,
          useValue: {
            currentTheme: themeSignal,
            toggleTheme: vi.fn(),
          },
        },
      ],
    }).compileComponents();
  });

  function renderProject(project: Project = TEST_PROJECT) {
    gridState.setActiveProject(project);
    const fixture = TestBed.createComponent(EditorComponent);
    fixture.detectChanges();
    return fixture;
  }

  function solvedResults(): SimulationResult {
    return {
      losses_mw: 1.2,
      residual: 0.00001,
      busResults: [
        { id: 'BUS_A', v_mag: 0.99, v_ang: -2, vm_a: 0.94, vm_b: 1, vm_c: 1.02 },
        { id: 'BUS_B', v_mag: 1.06, v_ang: 1 },
      ],
      lineResults: [{ id: 'LINE_1', p_flow: 36, q_flow: 8, loading_percent: 84 }],
      transformerResults: [{ id: 'TF_1', p_flow: 28, q_flow: 6, loading_percent: 106 }],
    };
  }

  function renderSolvedProject(): ReturnType<typeof renderProject> {
    const buses = makeBuses(2, index => index === 0 ? 4.16 : 12.47).map((bus, index) => ({
      ...bus,
      id: index === 0 ? 'BUS_A' : 'BUS_B',
    }));
    const line: Line = {
      id: 'LINE_1',
      from_bus: 'BUS_A',
      to_bus: 'BUS_B',
      name: 'Solved line',
      r_pu: 0.01,
      x_pu: 0.03,
      length_km: 1,
    };
    const transformer: Transformer = {
      id: 'TF_1',
      from_bus: 'BUS_A',
      to_bus: 'BUS_B',
      name: 'Solved transformer',
      r_pu: 0.01,
      x_pu: 0.04,
      tap: 1,
    };
    const project = makeProject('IEEE123_HEATMAP', 'IEEE 123 Heatmap', buses, [line], [transformer]);
    project.data.loads = [{
      id: 'LOAD_1',
      bus_id: 'BUS_B',
      name: 'Solved load',
      p_mw: 18,
      q_mvar: 4,
    }];
    gridState.setActiveProject(project);
    gridState.applySimulationResults(solvedResults());
    const fixture = TestBed.createComponent(EditorComponent);
    fixture.detectChanges();
    return fixture;
  }

  it('shows SLD labels by default', () => {
    const fixture = renderProject();

    const content = fixture.nativeElement.querySelector('#sld-canvas-content') as SVGGElement;
    const toggle = fixture.nativeElement.querySelector('#toggle-sld-labels-btn') as HTMLButtonElement;

    expect(content.classList.contains('sld-labels-hidden')).toBe(false);
    expect(content.querySelectorAll('text').length).toBeGreaterThan(0);
    expect(toggle.textContent).toContain('Hide Labels');
    expect(toggle.getAttribute('aria-pressed')).toBe('false');
  });

  it('updates the SLD workspace and SVG contrast tokens when the theme changes', () => {
    const fixture = renderProject();
    const root = fixture.nativeElement as HTMLElement;
    const workspace = root.querySelector('#sld-workspace') as HTMLElement;
    const busLabel = root.querySelector('[data-bus-id="BUS_1"] text') as SVGTextElement;

    expect(workspace.getAttribute('data-sld-theme')).toBe('dark');
    expect(workspace.classList.contains('sld-workspace')).toBe(true);
    expect(root.querySelector('#view-mode-selector-hud')?.classList.contains('sld-floating-panel')).toBe(true);
    expect(root.querySelector('#sld-east-pane')?.classList.contains('bg-app-surface')).toBe(true);
    expect(root.querySelector('#sld-south-pane')?.classList.contains('bg-app-surface')).toBe(true);
    expect(busLabel.getAttribute('fill')).toBe('var(--sld-label)');

    themeSignal.set('light');
    fixture.detectChanges();

    expect(workspace.getAttribute('data-sld-theme')).toBe('light');
    expect(root.querySelector('.sld-navigation')?.classList.contains('sld-floating-panel')).toBe(true);
  });

  it('enables Save only for changed network state and reports the request state', () => {
    const fixture = renderProject();
    const button = fixture.nativeElement.querySelector('#save-project-btn') as HTMLButtonElement;

    expect(button.disabled).toBe(true);
    expect(button.getAttribute('data-save-state')).toBe('saved');
    expect(button.textContent).toContain('Saved');

    projectDirtySignal.set(true);
    fixture.detectChanges();
    expect(button.disabled).toBe(false);
    expect(button.getAttribute('data-save-state')).toBe('dirty');
    expect(button.textContent).toContain('Save Changes');

    button.click();
    expect(saveActiveProjectMock).toHaveBeenCalledTimes(1);

    projectSavingSignal.set(true);
    fixture.detectChanges();
    expect(button.disabled).toBe(true);
    expect(button.getAttribute('data-save-state')).toBe('saving');
    expect(button.textContent).toContain('Saving');

    projectSavingSignal.set(false);
    projectSaveErrorSignal.set('Save failed');
    fixture.detectChanges();
    expect(button.disabled).toBe(false);
    expect(button.getAttribute('data-save-state')).toBe('error');
    expect(button.textContent).toContain('Retry Save');
  });

  it('keeps heatmap controls hidden until a simulation result exists', () => {
    const fixture = renderProject();

    expect(fixture.nativeElement.querySelector('#heatmap-selector-hud')).toBeNull();
    expect(fixture.nativeElement.querySelector('#heatmap-legend')).toBeNull();
  });

  it('enables available modes, renders the matching legend, and restores normal colors on Off', () => {
    const fixture = renderSolvedProject();
    const root = fixture.nativeElement as HTMLElement;
    const lineButton = root.querySelector('#heatmap-mode-line') as HTMLButtonElement;
    const transformerButton = root.querySelector('#heatmap-mode-transformer') as HTMLButtonElement;
    const voltageButton = root.querySelector('#heatmap-mode-voltage') as HTMLButtonElement;
    const offButton = root.querySelector('#heatmap-mode-off') as HTMLButtonElement;

    expect(lineButton.disabled).toBe(false);
    expect(transformerButton.disabled).toBe(false);
    expect(voltageButton.disabled).toBe(false);
    expect(root.querySelector('#heatmap-legend')).toBeNull();
    expect(root.querySelector('#voltage-class-legend')).not.toBeNull();

    lineButton.click();
    fixture.detectChanges();
    const line = root.querySelector('[data-line-id="LINE_1"] [data-line-conductor]') as SVGPolylineElement;
    expect(line.getAttribute('stroke')).toBe(heatmapColor('line', 84));
    expect(line.getAttribute('data-heatmap-value')).toBe('84');
    expect(root.querySelector('#heatmap-legend')?.textContent).toContain('LINE THERMAL LOADING');
    expect(root.querySelector('#heatmap-legend')?.textContent).toContain('% rating');
    expect(root.querySelector('[data-heatmap-legend-heading]')?.classList.contains('truncate')).toBe(false);
    expect(Number(root.querySelector('[data-load-id="LOAD_1"]')?.getAttribute('opacity'))).toBeLessThan(0.5);
    expect(Number(root.querySelector('[data-voltage-annotation]')?.getAttribute('opacity'))).toBeLessThan(1);
    expect(root.querySelector('#voltage-class-legend')).toBeNull();

    transformerButton.click();
    fixture.detectChanges();
    const transformer = root.querySelector('[data-transformer-id="TF_1"]') as SVGGElement;
    const transformerConnector = transformer.querySelector('[data-transformer-connector]') as SVGLineElement;
    const transformerGlyphs = Array.from(transformer.querySelectorAll('[data-transformer-glyph]')) as SVGCircleElement[];
    const transformerHalo = transformer.querySelector('[data-transformer-heatmap-halo]') as SVGCircleElement;
    const flowTelemetry = root.querySelector('[data-flow-telemetry]') as SVGTextElement;
    expect(transformer.getAttribute('data-heatmap-color')).toBe(heatmapColor('transformer', 106));
    expect(Number(transformerConnector.getAttribute('stroke-width'))).toBeGreaterThanOrEqual(3);
    expect(transformerGlyphs.every(glyph => Number(glyph.getAttribute('stroke-width')) >= 3)).toBe(true);
    expect(transformerHalo.getAttribute('stroke')).toBe(heatmapColor('transformer', 106));
    expect(Number(flowTelemetry.getAttribute('opacity'))).toBeLessThan(0.5);
    expect(root.querySelector('#heatmap-legend')?.textContent).toContain('TRANSFORMER LOADING');

    voltageButton.click();
    fixture.detectChanges();
    const bus = root.querySelector('[data-bus-id="BUS_A"] [data-bus-symbol]') as SVGElement;
    expect(bus.getAttribute('fill')).toBe(heatmapColor('voltage', 0.94));
    expect(Number(bus.getAttribute('stroke-width'))).toBeGreaterThanOrEqual(1.5);
    expect(bus.getAttribute('data-bus-heatmap-emphasis')).toBe('true');
    expect(bus.getAttribute('style')).toContain('drop-shadow');
    expect(root.querySelector('#heatmap-legend')?.textContent).toContain('BUS VOLTAGE');

    fixture.componentInstance.selectedId.set('LOAD_1');
    fixture.detectChanges();
    expect(root.querySelector('[data-load-id="LOAD_1"]')?.getAttribute('opacity')).toBe('1');
    fixture.componentInstance.selectedId.set(null);

    offButton.click();
    fixture.detectChanges();
    expect(root.querySelector('#heatmap-legend')).toBeNull();
    expect(root.querySelector('#voltage-class-legend')).not.toBeNull();
    expect(line.getAttribute('stroke')).not.toBe(heatmapColor('line', 84));
    expect(transformer.querySelector('[data-transformer-heatmap-halo]')).toBeNull();
    expect(transformerConnector.getAttribute('stroke-width')).toBe('1.5');
    expect(flowTelemetry.getAttribute('opacity')).toBe('1');
    expect(root.querySelector('[data-load-id="LOAD_1"]')?.getAttribute('opacity')).toBe('1');
    expect(root.querySelector('[data-voltage-annotation]')?.getAttribute('opacity')).toBe('1');
    expect(bus.getAttribute('data-bus-heatmap-emphasis')).toBeNull();
  });

  it('keeps the selected heatmap when switching to Map and resets it on project change', () => {
    const fixture = renderSolvedProject();
    const root = fixture.nativeElement as HTMLElement;

    fixture.componentInstance.setHeatmapMode('line');
    fixture.componentInstance.viewMode.set('map');
    fixture.detectChanges();

    const spatialView = root.querySelector('app-spatial-view') as HTMLElement;
    expect(spatialView.getAttribute('data-heatmap-mode')).toBe('line');
    expect(root.querySelector('#heatmap-legend')?.textContent).toContain('LINE THERMAL LOADING');

    gridState.setActiveProject(TEST_PROJECT);
    fixture.detectChanges();
    expect(fixture.componentInstance.heatmapMode()).toBe('off');
    expect(root.querySelector('#heatmap-selector-hud')).toBeNull();
  });

  it('disables loading modes whose current result has no finite loading values', () => {
    const buses = makeBuses(2).map((bus, index) => ({ ...bus, id: index === 0 ? 'BUS_A' : 'BUS_B' }));
    gridState.setActiveProject(makeProject('PARTIAL', 'Partial Result', buses));
    gridState.applySimulationResults({
      losses_mw: 0,
      residual: 0,
      busResults: [{ id: 'BUS_A', v_mag: 1, v_ang: 0 }],
      lineResults: [{ id: 'UNKNOWN', p_flow: 0, q_flow: 0, loading_percent: Number.NaN }],
    });
    const fixture = TestBed.createComponent(EditorComponent);
    fixture.detectChanges();
    const root = fixture.nativeElement as HTMLElement;

    expect((root.querySelector('#heatmap-mode-voltage') as HTMLButtonElement).disabled).toBe(false);
    expect((root.querySelector('#heatmap-mode-line') as HTMLButtonElement).disabled).toBe(true);
    expect((root.querySelector('#heatmap-mode-transformer') as HTMLButtonElement).disabled).toBe(true);
  });

  it('hides and restores every SLD canvas label', () => {
    const fixture = renderProject();

    const toggle = fixture.nativeElement.querySelector('#toggle-sld-labels-btn') as HTMLButtonElement;
    toggle.click();
    fixture.detectChanges();

    const hiddenContent = fixture.nativeElement.querySelector('#sld-canvas-content') as SVGGElement;
    const hiddenLabel = hiddenContent.querySelector('text') as SVGTextElement;
    expect(hiddenContent.classList.contains('sld-labels-hidden')).toBe(true);
    expect(getComputedStyle(hiddenLabel).display).toBe('none');
    expect(toggle.textContent).toContain('Show Labels');
    expect(toggle.getAttribute('aria-pressed')).toBe('true');

    toggle.click();
    fixture.detectChanges();

    expect(hiddenContent.classList.contains('sld-labels-hidden')).toBe(false);
    expect(getComputedStyle(hiddenLabel).display).not.toBe('none');
  });

  it('uses bus bars at 50 buses and spheres above 50 buses', () => {
    const fiftyBusFixture = renderProject(makeProject('GRID_50', '50 Bus Grid', makeBuses(50)));
    expect(fiftyBusFixture.nativeElement.querySelectorAll('[data-bus-symbol="bar"]')).toHaveLength(50);
    expect(fiftyBusFixture.nativeElement.querySelectorAll('[data-bus-symbol="sphere"]')).toHaveLength(0);
    fiftyBusFixture.destroy();

    const fiftyOneBusFixture = renderProject(makeProject('GRID_51', '51 Bus Grid', makeBuses(51)));
    expect(fiftyOneBusFixture.nativeElement.querySelectorAll('[data-bus-symbol="bar"]')).toHaveLength(0);
    expect(fiftyOneBusFixture.nativeElement.querySelectorAll('[data-bus-symbol="sphere"]')).toHaveLength(51);
  });

  it('colors three-phase distribution buses, lines, and legend by voltage class', () => {
    const buses = makeBuses(4, index => index < 2 ? 4.16 : 12.47).map((bus, index) => ({
      ...bus,
      id: ['BUS_A', 'BUS_B', 'BUS_C', 'BUS_D'][index],
    }));
    const lines: Line[] = [
      {
        id: 'LINE_LOW',
        from_bus: 'BUS_A',
        to_bus: 'BUS_B',
        name: 'Low-voltage feeder',
        r_pu: 0.01,
        x_pu: 0.03,
        length_km: 1,
      },
      {
        id: 'LINE_HIGH',
        from_bus: 'BUS_C',
        to_bus: 'BUS_D',
        name: 'High-voltage feeder',
        r_pu: 0.01,
        x_pu: 0.03,
        length_km: 1,
      },
    ];
    const fixture = renderProject(makeProject('IEEE123_CUSTOM', 'IEEE 123 Three Phase', buses, lines));
    const root = fixture.nativeElement as HTMLElement;

    const busA = root.querySelector('[data-bus-id="BUS_A"] [data-bus-symbol="bar"]') as SVGRectElement;
    const busB = root.querySelector('[data-bus-id="BUS_B"] [data-bus-symbol="bar"]') as SVGRectElement;
    const busC = root.querySelector('[data-bus-id="BUS_C"] [data-bus-symbol="bar"]') as SVGRectElement;
    const lowLine = root.querySelector('[data-line-id="LINE_LOW"] [data-line-conductor]') as SVGPolylineElement;
    const highLine = root.querySelector('[data-line-id="LINE_HIGH"] [data-line-conductor]') as SVGPolylineElement;
    const legend = root.querySelector('#voltage-class-legend') as HTMLElement;

    expect(busA.getAttribute('fill')).toBe(busB.getAttribute('fill'));
    expect(busA.getAttribute('fill')).not.toBe(busC.getAttribute('fill'));
    expect(lowLine.getAttribute('stroke')).toBe(busA.getAttribute('fill'));
    expect(highLine.getAttribute('stroke')).toBe(busC.getAttribute('fill'));
    expect(legend).not.toBeNull();
    expect(legend.querySelectorAll('[data-voltage-class]')).toHaveLength(2);
  });

  it('renders lower-kV SLD bus bars and lines thinner without shrinking hit targets', () => {
    const buses = makeBuses(4, index => index < 2 ? 4.16 : 12.47).map((bus, index) => ({
      ...bus,
      id: ['BUS_A', 'BUS_B', 'BUS_C', 'BUS_D'][index],
    }));
    const lines: Line[] = [
      { ...makeLine('LINE_LOW'), from_bus: 'BUS_A', to_bus: 'BUS_B' },
      { ...makeLine('LINE_HIGH'), from_bus: 'BUS_C', to_bus: 'BUS_D' },
    ];
    const fixture = renderProject(makeProject('BAR_THICKNESS', 'Bar thickness', buses, lines));
    const root = fixture.nativeElement as HTMLElement;
    const lowBus = root.querySelector('[data-bus-id="BUS_A"] [data-bus-geometry]') as SVGRectElement;
    const highBus = root.querySelector('[data-bus-id="BUS_C"] [data-bus-geometry]') as SVGRectElement;
    const lowLine = root.querySelector('[data-line-id="LINE_LOW"] [data-line-conductor]') as SVGPolylineElement;
    const highLine = root.querySelector('[data-line-id="LINE_HIGH"] [data-line-conductor]') as SVGPolylineElement;
    const lineHitTargets = root.querySelectorAll('[data-line-id] polyline[stroke="transparent"]');
    const busHitTargets = root.querySelectorAll('[data-bus-id] rect[fill="transparent"]');

    expect(Number(lowBus.getAttribute('height'))).toBeLessThan(Number(highBus.getAttribute('height')));
    expect(Number(lowLine.getAttribute('stroke-width'))).toBeLessThan(Number(highLine.getAttribute('stroke-width')));
    expect(lowBus.getAttribute('data-nominal-kv')).toBe('4.16');
    expect(highBus.getAttribute('data-nominal-kv')).toBe('12.47');
    expect(Array.from(lineHitTargets).map(target => target.getAttribute('stroke-width')))
      .toEqual(['12', '12']);
    expect(Array.from(busHitTargets).map(target => target.getAttribute('width')))
      .toEqual(['60', '60', '60', '60']);

    fixture.componentInstance.selectedId.set('LINE_LOW');
    fixture.componentInstance.selectedType.set('line');
    fixture.detectChanges();
    const lowLineOutlineWidth = root.querySelector(
      '[data-line-id="LINE_LOW"] [data-selection-outline]',
    )?.getAttribute('stroke-width');
    fixture.componentInstance.selectedId.set('LINE_HIGH');
    fixture.detectChanges();
    expect(lowLineOutlineWidth).toBe('7');
    expect(root.querySelector('[data-line-id="LINE_HIGH"] [data-selection-outline]')
      ?.getAttribute('stroke-width')).toBe(lowLineOutlineWidth);

    fixture.componentInstance.selectedId.set('BUS_A');
    fixture.componentInstance.selectedType.set('bus');
    fixture.detectChanges();
    const lowBusOutlineHeight = root.querySelector(
      '[data-bus-id="BUS_A"] [data-selection-outline]',
    )?.getAttribute('height');
    fixture.componentInstance.selectedId.set('BUS_C');
    fixture.detectChanges();
    expect(lowBusOutlineHeight).toBe('12');
    expect(root.querySelector('[data-bus-id="BUS_C"] [data-selection-outline]')
      ?.getAttribute('height')).toBe(lowBusOutlineHeight);
  });

  it('colors routed IEEE DataPORT Meshed spheres and lines by voltage class', () => {
    const buses = makeBuses(51, index => index < 49 ? 0.4 : 22).map(bus => ({
      ...bus,
      lat: bus.y,
      lng: bus.x,
    }));
    const lines: Line[] = [
      {
        id: 'LINE_LOW',
        from_bus: 'BUS_1',
        to_bus: 'BUS_2',
        name: 'Low-voltage routed feeder',
        r_pu: 0.01,
        x_pu: 0.03,
        length_km: 1,
        coordinates: [
          { lat: buses[0].lat!, lng: buses[0].lng! },
          { lat: 100, lng: 115 },
          { lat: buses[1].lat!, lng: buses[1].lng! },
        ],
      },
      {
        id: 'LINE_HIGH',
        from_bus: 'BUS_50',
        to_bus: 'BUS_51',
        name: 'High-voltage routed feeder',
        r_pu: 0.01,
        x_pu: 0.03,
        length_km: 1,
        coordinates: [
          { lat: buses[49].lat!, lng: buses[49].lng! },
          { lat: 350, lng: 395 },
          { lat: buses[50].lat!, lng: buses[50].lng! },
        ],
      },
    ];
    const fixture = renderProject(makeProject(
      'IEEE_DATAPORT_MESHED',
      'Ieee Dataport Meshed',
      buses,
      lines,
    ));
    const root = fixture.nativeElement as HTMLElement;
    const lowBus = root.querySelector(
      '[data-bus-id="BUS_1"] [data-bus-symbol="sphere"] circle',
    ) as SVGCircleElement;
    const highBus = root.querySelector(
      '[data-bus-id="BUS_50"] [data-bus-symbol="sphere"] circle',
    ) as SVGCircleElement;
    const lowLine = root.querySelector(
      '[data-line-id="LINE_LOW"] [data-line-conductor]',
    ) as SVGPolylineElement;
    const highLine = root.querySelector(
      '[data-line-id="LINE_HIGH"] [data-line-conductor]',
    ) as SVGPolylineElement;
    const legend = root.querySelector('#voltage-class-legend') as HTMLElement;
    const legendClasses = Array.from(legend.querySelectorAll('[data-voltage-class]'))
      .map(entry => entry.getAttribute('data-voltage-class'));

    expect(root.querySelectorAll('[data-bus-symbol="sphere"]')).toHaveLength(51);
    expect(root.querySelectorAll('[data-bus-symbol="bar"]')).toHaveLength(0);
    expect(legendClasses).toEqual(['0.4', '22']);
    expect(legend.textContent).toContain('0.4 kV');
    expect(legend.textContent).toContain('22 kV');
    expect(lowBus.getAttribute('fill')).toBe('#56B4E9');
    expect(highBus.getAttribute('fill')).toBe('#E69F00');
    expect(lowBus.getAttribute('fill')).not.toBe(highBus.getAttribute('fill'));
    expect(lowLine.tagName.toLowerCase()).toBe('polyline');
    expect(highLine.tagName.toLowerCase()).toBe('polyline');
    expect(lowLine.getAttribute('data-line-routed')).toBe('true');
    expect(highLine.getAttribute('data-line-routed')).toBe('true');
    expect(lowLine.getAttribute('stroke')).toBe(lowBus.getAttribute('fill'));
    expect(highLine.getAttribute('stroke')).toBe(highBus.getAttribute('fill'));
  });

  it('renders routed lower-kV SLD spheres and lines smaller than higher-kV peers', () => {
    const buses = makeBuses(51, index => index < 49 ? 0.4 : 22).map(bus => ({
      ...bus,
      lat: bus.y,
      lng: bus.x,
    }));
    const lines: Line[] = [
      {
        ...makeLine('LINE_LOW'),
        from_bus: 'BUS_1',
        to_bus: 'BUS_2',
        coordinates: [
          { lat: buses[0].lat!, lng: buses[0].lng! },
          { lat: 100, lng: 115 },
          { lat: buses[1].lat!, lng: buses[1].lng! },
        ],
      },
      {
        ...makeLine('LINE_HIGH'),
        from_bus: 'BUS_50',
        to_bus: 'BUS_51',
        coordinates: [
          { lat: buses[49].lat!, lng: buses[49].lng! },
          { lat: 350, lng: 395 },
          { lat: buses[50].lat!, lng: buses[50].lng! },
        ],
      },
    ];
    const fixture = renderProject(makeProject(
      'IEEE_DATAPORT_THICKNESS',
      'Ieee Dataport Thickness',
      buses,
      lines,
    ));
    const root = fixture.nativeElement as HTMLElement;
    const lowBus = root.querySelector('[data-bus-id="BUS_1"] [data-bus-geometry]') as SVGCircleElement;
    const highBus = root.querySelector('[data-bus-id="BUS_50"] [data-bus-geometry]') as SVGCircleElement;
    const lowLine = root.querySelector('[data-line-id="LINE_LOW"] [data-line-conductor]') as SVGPolylineElement;
    const highLine = root.querySelector('[data-line-id="LINE_HIGH"] [data-line-conductor]') as SVGPolylineElement;

    expect(Number(lowBus.getAttribute('r'))).toBeLessThan(Number(highBus.getAttribute('r')));
    expect(Number(lowLine.getAttribute('stroke-width'))).toBeLessThan(Number(highLine.getAttribute('stroke-width')));
    expect(lowLine.getAttribute('data-line-routed')).toBe('true');
    expect(highLine.getAttribute('data-line-routed')).toBe('true');
    expect(Number(lowBus.closest('[data-bus-symbol]')?.getAttribute('data-voltage-scale')))
      .toBeLessThan(Number(highBus.closest('[data-bus-symbol]')?.getAttribute('data-voltage-scale')));

    fixture.componentInstance.selectedId.set('BUS_1');
    fixture.componentInstance.selectedType.set('bus');
    fixture.detectChanges();
    const lowOutlineRadius = root.querySelector(
      '[data-bus-id="BUS_1"] [data-selection-outline]',
    )?.getAttribute('r');
    fixture.componentInstance.selectedId.set('BUS_50');
    fixture.detectChanges();
    expect(lowOutlineRadius).toBe('9');
    expect(root.querySelector('[data-bus-id="BUS_50"] [data-selection-outline]')
      ?.getAttribute('r')).toBe(lowOutlineRadius);
  });

  it('keeps multi-voltage non-three-phase networks neutral and omits the legend', () => {
    const buses = makeBuses(4, index => index < 2 ? 4.16 : 12.47);
    const lines: Line[] = [{
      id: 'LINE_1',
      from_bus: 'BUS_1',
      to_bus: 'BUS_2',
      name: 'DataPort feeder',
      r_pu: 0.01,
      x_pu: 0.03,
      length_km: 1,
    }];
    const fixture = renderProject(makeProject('DATAPORT_CUSTOM', 'DataPort Low Voltage', buses, lines));
    const root = fixture.nativeElement as HTMLElement;
    const bus = root.querySelector('[data-bus-id="BUS_1"] [data-bus-symbol="bar"]') as SVGRectElement;
    const line = root.querySelector('[data-line-id="LINE_1"] [data-line-conductor]') as SVGPolylineElement;

    expect(bus.getAttribute('fill')).toBe('#E0E0E0');
    expect(line.getAttribute('stroke')).toBe('#325055');
    expect(root.querySelector('#voltage-class-legend')).toBeNull();
  });

  it('requires complete phase telemetry before styling a custom solved feeder', () => {
    const incompleteTelemetryBuses = makeBuses(2).map((bus, index) => index === 0
      ? { ...bus, vm_a: 1.01 }
      : bus);
    const incompleteFixture = renderProject(makeProject(
      'CUSTOM_FEEDER',
      'Custom feeder',
      incompleteTelemetryBuses,
    ));
    expect(incompleteFixture.nativeElement.querySelector('#voltage-class-legend')).toBeNull();
    incompleteFixture.destroy();

    const completeTelemetryBuses = makeBuses(2).map((bus, index) => index === 0
      ? { ...bus, vm_a: 1.01, vm_b: 0.99, vm_c: 1 }
      : bus);
    const completeFixture = renderProject(makeProject(
      'CUSTOM_FEEDER',
      'Custom feeder',
      completeTelemetryBuses,
    ));
    expect(completeFixture.nativeElement.querySelector('#voltage-class-legend')).not.toBeNull();
  });

  it('renders bent stored line geometry as one routed polyline and reports coverage', () => {
    const line = makeLine('LINE_BENT', [
      { lat: 0, lng: 0 },
      { lat: 5, lng: 2 },
      { lat: 10, lng: 10 },
    ]);
    const fixture = renderProject(makeProject('GEO_GRID', 'Geometry Grid', makeGeoBuses(), [line]));
    const conductor = fixture.nativeElement.querySelector(
      '[data-line-id="LINE_BENT"] [data-line-conductor]',
    ) as SVGPolylineElement;
    const status = fixture.nativeElement.querySelector('#line-geometry-status') as HTMLElement;

    expect(conductor.tagName.toLowerCase()).toBe('polyline');
    expect(conductor.getAttribute('points')).toBe('100,300 120,250 200,200');
    expect(conductor.getAttribute('data-line-routed')).toBe('true');
    expect(fixture.nativeElement.querySelectorAll('[data-line-id="LINE_BENT"] polyline')).toHaveLength(2);
    expect(status.getAttribute('data-routed-lines')).toBe('1');
    expect(status.getAttribute('data-total-lines')).toBe('1');
    expect(status.textContent).toContain('1 / 1');

    fixture.componentInstance.selectedId.set('LINE_BENT');
    fixture.componentInstance.selectedType.set('line');
    fixture.detectChanges();
    const selectionOutline = fixture.nativeElement.querySelector(
      '[data-line-id="LINE_BENT"] [data-selection-outline]',
    ) as SVGPolylineElement;
    expect(conductor.getAttribute('stroke-width')).toBe('2');
    expect(conductor.getAttribute('opacity')).toBe('1');
    expect(selectionOutline.getAttribute('stroke-width')).toBe('7');
  });

  it('orients reversed stored coordinates from the from bus to the to bus', () => {
    const line = makeLine('LINE_REVERSED', [
      { lat: 10, lng: 10 },
      { lat: 5, lng: 2 },
      { lat: 0, lng: 0 },
    ]);
    const fixture = renderProject(makeProject('GEO_GRID', 'Geometry Grid', makeGeoBuses(), [line]));
    const conductor = fixture.nativeElement.querySelector('[data-line-conductor]') as SVGPolylineElement;

    expect(conductor.getAttribute('points')).toBe('100,300 120,250 200,200');
    expect(conductor.getAttribute('data-line-routed')).toBe('true');
  });

  it('snaps stored route endpoints to live bus positions while preserving its bends', () => {
    const line = makeLine('LINE_DRAGGED', [
      { lat: 0, lng: 0 },
      { lat: 5, lng: 2 },
      { lat: 10, lng: 10 },
    ]);
    const fixture = renderProject(makeProject('GEO_GRID', 'Geometry Grid', makeGeoBuses(), [line]));

    fixture.componentInstance.draggedBusId.set('BUS_A');
    fixture.componentInstance.draggedX.set(75);
    fixture.componentInstance.draggedY.set(325);
    fixture.detectChanges();

    const conductor = fixture.nativeElement.querySelector('[data-line-conductor]') as SVGPolylineElement;
    expect(conductor.getAttribute('points')).toBe('75,325 120,250 200,200');
  });

  it('falls back to straight polylines for missing or malformed stored coordinates', () => {
    const missing = makeLine('LINE_MISSING');
    const malformed = makeLine('LINE_MALFORMED', [
      { lat: 0, lng: 0 },
      { lat: Number.NaN, lng: 10 },
    ]);
    const fixture = renderProject(makeProject(
      'GEO_GRID',
      'Geometry Grid',
      makeGeoBuses(),
      [missing, malformed],
    ));

    const conductors = Array.from(
      fixture.nativeElement.querySelectorAll('[data-line-conductor]'),
    ) as SVGPolylineElement[];
    expect(conductors).toHaveLength(2);
    expect(conductors.map(conductor => conductor.getAttribute('points'))).toEqual([
      '100,300 200,200',
      '100,300 200,200',
    ]);
    expect(conductors.every(conductor => conductor.getAttribute('data-line-routed') === 'false')).toBe(true);
    expect(fixture.nativeElement.querySelector('#line-geometry-status')).toBeNull();
  });

  it('uses the routed path midpoint and local tangent for flow indicators', () => {
    const line: Line = {
      ...makeLine('LINE_FLOW', [
        { lat: 0, lng: 0 },
        { lat: 0, lng: 10 },
        { lat: 10, lng: 10 },
      ]),
      solved_p_flow: 42,
    };
    const fixture = renderProject(makeProject('GEO_GRID', 'Geometry Grid', makeGeoBuses(), [line]));
    const route = fixture.componentInstance.sldLineRoutes().get('LINE_FLOW');
    const arrow = fixture.nativeElement.querySelector('[data-line-id="LINE_FLOW"] polygon') as SVGPolygonElement;

    expect(route?.midpoint).toEqual({ x: 200, y: 300 });
    expect(route?.tangent).toEqual({ x: 100, y: 0 });
    expect(arrow.getAttribute('points')).toBe('206,300 194,304 194,296');
  });
});
