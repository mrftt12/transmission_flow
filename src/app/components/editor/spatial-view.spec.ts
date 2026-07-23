import { TestBed } from '@angular/core/testing';
import * as THREE from 'three';
import type { Bus, Line, Project } from '../../models/grid.models';
import { GridStateService } from '../../services/grid-state.service';
import { SpatialViewComponent } from './spatial-view';
import { createVoltageThicknessDomain, voltageThicknessScale } from './voltage-thickness.utils';

interface TestAsset {
  id: string;
  class: string;
  nominalKv?: number;
  voltageScale?: number;
  mapGeometryScale?: number;
}

interface TestDrawMetadata {
  id: string;
  nominalKv: number | null;
  voltageScale: number;
  mapGeometryScale: number;
  visualHalfWidth: number;
  conductorSpacing: number;
  hitConductorSpacing: number;
  color: string;
}

interface TestableSpatialView {
  getAssets(): TestAsset[];
  rootGroup: THREE.Group;
  buildGeospatialGridModel(): void;
  mapMetersPerPixelAtAnchor(): number;
}

function makeBus(
  id: string,
  name: string,
  baseKv: number,
  lat: number,
  lng: number,
  substationName = name,
): Bus {
  return {
    id,
    name,
    x: lng,
    y: lat,
    lat,
    lng,
    base_kv: baseKv,
    type: id === 'LV_A' ? 'slack' : 'pq',
    substation_name: substationName,
  };
}

function makeLine(id: string, fromBus: string, toBus: string, offset: number): Line {
  return {
    id,
    from_bus: fromBus,
    to_bus: toBus,
    name: id,
    r_pu: 0.01,
    x_pu: 0.03,
    length_km: 1,
    coordinates: [
      { lat: 33.79 + offset, lng: -117.87 },
      { lat: 33.80 + offset, lng: -117.84 },
    ],
  };
}

function makeProject(buses: Bus[], lines: Line[]): Project {
  return {
    id: 'VOLTAGE_MAP_TEST',
    name: 'Voltage map test',
    description: 'Spatial voltage hierarchy fixture',
    createdAt: '2026-01-01T00:00:00.000Z',
    updatedAt: '2026-01-01T00:00:00.000Z',
    data: { buses, lines, generators: [], loads: [], transformers: [] },
  };
}

describe('SpatialViewComponent voltage geometry', () => {
  let gridState: GridStateService;

  beforeEach(async () => {
    gridState = new GridStateService();
    await TestBed.configureTestingModule({
      imports: [SpatialViewComponent],
      providers: [{ provide: GridStateService, useValue: gridState }],
    }).compileComponents();
  });

  it('carries the shared voltage scale into lines and highest-kV grouped substations', () => {
    const buses = [
      makeBus('LV_A', 'LV A', 0.4, 33.79, -117.87, 'Mixed'),
      makeBus('HV_A', 'HV A', 22, 33.791, -117.869, 'Mixed'),
      makeBus('LV_B', 'LV B', 0.4, 33.80, -117.84, 'Low'),
      makeBus('HV_B', 'HV B', 22, 33.801, -117.839, 'High'),
    ];
    gridState.setActiveProject(makeProject(buses, [
      makeLine('LINE_LOW', 'LV_A', 'LV_B', 0),
      makeLine('LINE_HIGH', 'HV_A', 'HV_B', 0.001),
    ]));
    const fixture = TestBed.createComponent(SpatialViewComponent);
    const component = fixture.componentInstance as unknown as TestableSpatialView;
    const assets = component.getAssets();
    const domain = createVoltageThicknessDomain(buses.map(bus => bus.base_kv));
    const lowLine = assets.find(asset => asset.id === 'LINE_LOW')!;
    const highLine = assets.find(asset => asset.id === 'LINE_HIGH')!;
    const mixedStation = assets.find(asset => asset.id === 'SUB_Mixed')!;

    expect(lowLine.nominalKv).toBe(0.4);
    expect(highLine.nominalKv).toBe(22);
    expect(lowLine.voltageScale).toBe(voltageThicknessScale(0.4, domain));
    expect(highLine.voltageScale).toBe(voltageThicknessScale(22, domain));
    expect(lowLine.voltageScale).toBeLessThan(highLine.voltageScale!);
    expect(lowLine.mapGeometryScale).toBeLessThan(lowLine.voltageScale!);
    expect(highLine.mapGeometryScale).toBeLessThan(highLine.voltageScale!);
    expect(mixedStation.nominalKv).toBe(22);
    expect(mixedStation.voltageScale).toBe(highLine.voltageScale);
    expect(mixedStation.mapGeometryScale).toBe(highLine.mapGeometryScale);
  });

  it('keeps large networks in two bounded meshes while varying batched ribbon width', () => {
    const buses = [
      makeBus('LV_A', 'LV A', 0.4, 33.79, -117.87, 'Low'),
      makeBus('HV_A', 'HV A', 22, 33.80, -117.84, 'High'),
    ];
    const lines = Array.from({ length: 251 }, (_, index) => index % 2 === 0
      ? makeLine(`LINE_${index}`, 'LV_A', 'HV_A', index * 0.000001)
      : makeLine(`LINE_${index}`, 'HV_A', 'LV_A', index * 0.000001));
    gridState.setActiveProject(makeProject(buses, lines));
    const fixture = TestBed.createComponent(SpatialViewComponent);
    const component = fixture.componentInstance as unknown as TestableSpatialView;
    component.rootGroup = new THREE.Group();
    component.buildGeospatialGridModel();

    const conductor = component.rootGroup.getObjectByName('batched-grid-conductors') as THREE.Mesh;
    const hitTarget = component.rootGroup.getObjectByName('batched-grid-conductor-hit-target') as THREE.Mesh;
    const position = conductor.geometry.getAttribute('position') as THREE.BufferAttribute;
    const hitPosition = hitTarget.geometry.getAttribute('position') as THREE.BufferAttribute;
    const vertex = (index: number) => new THREE.Vector3().fromBufferAttribute(position, index);
    const hitVertex = (index: number) => new THREE.Vector3().fromBufferAttribute(hitPosition, index);
    const lowWidth = vertex(0).distanceTo(vertex(5));
    const highWidth = vertex(18).distanceTo(vertex(23));
    const lowHitWidth = hitVertex(0).distanceTo(hitVertex(5));
    const highHitWidth = hitVertex(18).distanceTo(hitVertex(23));
    const lowHitSpacing = hitVertex(0).add(hitVertex(5)).multiplyScalar(0.5)
      .distanceTo(hitVertex(6).add(hitVertex(11)).multiplyScalar(0.5));
    const highHitSpacing = hitVertex(18).add(hitVertex(23)).multiplyScalar(0.5)
      .distanceTo(hitVertex(24).add(hitVertex(29)).multiplyScalar(0.5));
    const drawMetadata = conductor.userData['drawMetadata'] as TestDrawMetadata[];
    const lowMetadata = drawMetadata.find(metadata => metadata.id === 'LINE_0')!;
    const highMetadata = drawMetadata.find(metadata => metadata.id === 'LINE_1')!;
    const metersPerPixel = component.mapMetersPerPixelAtAnchor();
    const batchedMeshes: THREE.Object3D[] = [];
    component.rootGroup.traverse(object => {
      if (object.name.startsWith('batched-grid-conductor')) batchedMeshes.push(object);
    });

    expect(conductor).toBeInstanceOf(THREE.Mesh);
    expect(hitTarget).toBeInstanceOf(THREE.Mesh);
    expect(batchedMeshes).toHaveLength(2);
    expect(position.count).toBe(251 * 3 * 6);
    expect(lowMetadata.nominalKv).toBe(0.4);
    expect(highMetadata.nominalKv).toBe(22);
    expect(lowMetadata.mapGeometryScale).toBeLessThan(lowMetadata.voltageScale);
    expect(highMetadata.mapGeometryScale).toBeLessThan(highMetadata.voltageScale);
    expect(lowMetadata.visualHalfWidth).toBeLessThan(highMetadata.visualHalfWidth / 4);
    expect(lowMetadata.conductorSpacing).toBeLessThan(highMetadata.conductorSpacing / 4);
    expect(lowMetadata.hitConductorSpacing).toBe(highMetadata.hitConductorSpacing);
    expect(highMetadata.visualHalfWidth / metersPerPixel).toBeLessThanOrEqual(0.8);
    expect(highMetadata.conductorSpacing / metersPerPixel).toBeLessThanOrEqual(1.4);
    expect(highHitWidth / metersPerPixel).toBeLessThanOrEqual(8);
    expect(highHitSpacing / metersPerPixel).toBeLessThanOrEqual(1.75);
    expect(new THREE.Color(lowMetadata.color).g).toBeLessThan(new THREE.Color(highMetadata.color).g);
    expect(lowWidth).toBeCloseTo(lowMetadata.visualHalfWidth * 2, 4);
    expect(highWidth).toBeCloseTo(highMetadata.visualHalfWidth * 2, 4);
    expect(lowHitWidth).toBeCloseTo(highHitWidth, 4);
    expect(lowHitSpacing).toBeCloseTo(highHitSpacing, 4);
    expect(conductor.userData['voltageScales']).toHaveLength(251);
    expect(conductor.userData['mapGeometryScales']).toHaveLength(251);
    expect(conductor.userData['triangleAssetIndices'].slice(0, 7)).toEqual([0, 0, 0, 0, 0, 0, 1]);
    expect((conductor.material as THREE.MeshBasicMaterial).opacity).toBeLessThan(0.85);
    const lowStation = component.rootGroup.getObjectByName('SUB_Low')!;
    const highStation = component.rootGroup.getObjectByName('SUB_High')!;
    expect(lowStation.userData['voltageScale']).toBeLessThan(highStation.userData['voltageScale']);
    expect(lowStation.userData['mapGeometryScale']).toBeLessThan(highStation.userData['mapGeometryScale']);
    expect(lowStation.children[0].scale.x).toBeLessThan(highStation.children[0].scale.x);
    const lowStationHit = lowStation.getObjectByName('substation-hit-target-SUB_Low') as THREE.Mesh;
    const highStationHit = highStation.getObjectByName('substation-hit-target-SUB_High') as THREE.Mesh;
    expect(lowStationHit.scale.x).toBe(highStationHit.scale.x);
    expect((lowStationHit.geometry as THREE.BoxGeometry).parameters.width)
      .toBe((highStationHit.geometry as THREE.BoxGeometry).parameters.width);
  });

  it('scales detailed tube radii and corridor spacing while keeping hit radii stable', () => {
    const buses = [
      makeBus('LV_A', 'LV A', 0.4, 33.79, -117.87, 'Low'),
      makeBus('HV_A', 'HV A', 22, 33.80, -117.84, 'High'),
    ];
    gridState.setActiveProject(makeProject(buses, [
      makeLine('LINE_LOW', 'LV_A', 'HV_A', 0),
      makeLine('LINE_HIGH', 'HV_A', 'LV_A', 0),
    ]));
    const fixture = TestBed.createComponent(SpatialViewComponent);
    const component = fixture.componentInstance as unknown as TestableSpatialView;
    component.rootGroup = new THREE.Group();
    component.buildGeospatialGridModel();

    const renderedSegments: THREE.Mesh[] = [];
    component.rootGroup.traverse(object => {
      if (object instanceof THREE.Mesh && object.userData['assetId']) renderedSegments.push(object);
    });
    const mesh = (assetId: string, conductorIndex: number, renderLayer: string) => renderedSegments.find(segment =>
      segment.userData['assetId'] === assetId &&
      segment.userData['conductorIndex'] === conductorIndex &&
      segment.userData['segmentIndex'] === 0 &&
      segment.userData['renderLayer'] === renderLayer,
    )!;
    const cylinderRadius = (segment: THREE.Mesh) =>
      (segment.geometry as THREE.CylinderGeometry).parameters.radiusTop;
    const lowCore = mesh('LINE_LOW', 0, 'core');
    const highCore = mesh('LINE_HIGH', 0, 'core');
    const lowSpacing = lowCore.position.distanceTo(mesh('LINE_LOW', 1, 'core').position);
    const highSpacing = highCore.position.distanceTo(mesh('LINE_HIGH', 1, 'core').position);
    const lowHitSpacing = mesh('LINE_LOW', 0, 'hit').position
      .distanceTo(mesh('LINE_LOW', 1, 'hit').position);
    const highHitSpacing = mesh('LINE_HIGH', 0, 'hit').position
      .distanceTo(mesh('LINE_HIGH', 1, 'hit').position);

    expect(cylinderRadius(lowCore)).toBeLessThan(cylinderRadius(highCore));
    expect(lowSpacing).toBeLessThan(highSpacing);
    expect(cylinderRadius(mesh('LINE_LOW', 0, 'hit')))
      .toBe(cylinderRadius(mesh('LINE_HIGH', 0, 'hit')));
    expect(lowHitSpacing).toBeCloseTo(highHitSpacing, 4);
  });
});
