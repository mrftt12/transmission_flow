import { Component, ElementRef, OnInit, OnDestroy, ViewChild, ChangeDetectionStrategy, signal, inject, effect, computed, input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { MatIconModule } from '@angular/material/icon';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GridStateService } from '../../services/grid-state.service';
import type { Project } from '../../models/grid.models';
import { finiteMetric, heatmapColor, type HeatmapMode, worstVoltageMetric } from './heatmap.utils';
import { loadGoogleMapsApi } from './google-maps-loader';
import {
  MAX_VOLTAGE_THICKNESS_SCALE,
  MIN_VOLTAGE_THICKNESS_SCALE,
  NEUTRAL_VOLTAGE_THICKNESS_SCALE,
  createVoltageThicknessDomain,
  voltageThicknessScale,
} from './voltage-thickness.utils';

interface InfrastructureAsset {
  id: string;
  name: string;
  class: string;
  subtype: string;
  coordinates: { lat: number; lng: number }[];
  heatmapValue?: number;
  nominalKv?: number;
  voltageScale?: number;
  mapGeometryScale?: number;
}

interface BatchedLineDrawMetadata {
  id: string;
  nominalKv: number | null;
  voltageScale: number;
  mapGeometryScale: number;
  visualHalfWidth: number;
  conductorSpacing: number;
  hitConductorSpacing: number;
  color: string;
}

interface ConductorPulse {
  mesh: THREE.Mesh;
  curve: THREE.QuadraticBezierCurve3;
  progress: number;
  speed: number;
}

const DETAILED_LINE_SEGMENT_LIMIT = 250;
const MAP_MIN_VOLTAGE_GEOMETRY_SCALE = 0.18;
const MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE = 1;
const MAP_MAX_VOLTAGE_GEOMETRY_SCALE = 1.15;
const MAP_MIN_OFF_MODE_LUMINANCE = 0.38;
const WEB_MERCATOR_METERS_PER_PIXEL_AT_EQUATOR = 156543.03392;
const MAP_POWER_LINE_HALF_WIDTH_PX = 0.65;
const MAP_CABLE_HALF_WIDTH_PX = 0.45;
const MAP_POWER_LINE_GLOW_RADIUS_PX = 1.2;
const MAP_CABLE_GLOW_RADIUS_PX = 0.8;
const MAP_CONDUCTOR_SPACING_PX = 1.15;
const MAP_HIT_HALF_WIDTH_PX = 3.75;
const MAP_HIT_CONDUCTOR_SPACING_PX = 1.5;
const MAP_POWER_LINE_PULSE_RADIUS_PX = 1.4;
const MAP_CABLE_PULSE_RADIUS_PX = 1;

interface StreetViewPanoramaInstance {
  addListener(event: string, callback: () => void): void;
  getVisible(): boolean;
  setVisible(visible: boolean): void;
}

interface GoogleMapInstance {
  panTo(coords: { lat: number; lng: number }): void;
  setZoom(z: number): void;
  setTilt(t: number): void;
  getTilt(): number;
  setHeading(h: number): void;
  getHeading(): number;
  setCenter(coords: { lat: number; lng: number }): void;
  addListener(event: string, callback: () => void): void;
  getRenderingType?(): string;
  setMapTypeId(id: string): void;
  setOptions(options: unknown): void;
  getStreetView?(): StreetViewPanoramaInstance;
}

interface WebGLOverlayViewInstance {
  onAdd: () => void;
  onContextRestored: (options: { gl: WebGLRenderingContext }) => void;
  onDraw: (options: { transformer: GoogleMapTransformer }) => void;
  setMap(map: unknown): void;
  requestRedraw(): void;
}

interface GoogleMapTransformer {
  getViewProjectionMatrix(): number[];
  fromLatLngAltitude(options: { lat: number; lng: number; altitude: number }): number[];
}

interface GoogleMapsAPI {
  Map: new (el: HTMLElement, options: unknown) => GoogleMapInstance;
  WebGLOverlayView: new () => WebGLOverlayViewInstance;
  importLibrary(name: string): Promise<{
    Map: new (el: HTMLElement, options: unknown) => GoogleMapInstance;
    WebGLOverlayView: new () => WebGLOverlayViewInstance;
  }>;
}

// Procedural spatial grid dataset for Orange, CA
const ORANGE_ASSETS: InfrastructureAsset[] = [
  // Substations
  {
    id: 'SUB_ORANGE_W',
    name: 'Orange West 115kV Substation',
    class: 'substation',
    subtype: 'power',
    coordinates: [{ lat: 33.7932, lng: -117.8677 }]
  },
  {
    id: 'SUB_ORANGE_E',
    name: 'Orange East 115kV Substation',
    class: 'substation',
    subtype: 'power',
    coordinates: [{ lat: 33.8010, lng: -117.8360 }]
  },
  // Generator
  {
    id: 'GEN_ORANGE_COGEN',
    name: 'Orange Cogen Unit 1',
    class: 'generator',
    subtype: 'power',
    coordinates: [{ lat: 33.7915, lng: -117.8720 }]
  },
  // Transformers
  {
    id: 'XFMR_ORANGE_1',
    name: 'Step-Up Transformer T-1',
    class: 'transformer',
    subtype: 'power',
    coordinates: [{ lat: 33.7934, lng: -117.8672 }]
  },
  {
    id: 'XFMR_ORANGE_2',
    name: 'Step-Down Transformer T-2',
    class: 'transformer',
    subtype: 'power',
    coordinates: [{ lat: 33.8008, lng: -117.8365 }]
  },
  // Transmission Towers (Steel Lattice)
  {
    id: 'TWR_1',
    name: 'Transmission Tower #1',
    class: 'power_tower',
    subtype: 'power',
    coordinates: [{ lat: 33.7947, lng: -117.8615 }]
  },
  {
    id: 'TWR_2',
    name: 'Transmission Tower #2',
    class: 'power_tower',
    subtype: 'power',
    coordinates: [{ lat: 33.7964, lng: -117.8550 }]
  },
  {
    id: 'TWR_3',
    name: 'Transmission Tower #3',
    class: 'power_tower',
    subtype: 'power',
    coordinates: [{ lat: 33.7981, lng: -117.8485 }]
  },
  {
    id: 'TWR_4',
    name: 'Transmission Tower #4',
    class: 'power_tower',
    subtype: 'power',
    coordinates: [{ lat: 33.7996, lng: -117.8420 }]
  },
  // Utility Poles
  {
    id: 'POL_1',
    name: 'Utility Pole #1',
    class: 'utility_pole',
    subtype: 'utility',
    coordinates: [{ lat: 33.7912, lng: -117.8677 }]
  },
  {
    id: 'POL_2',
    name: 'Utility Pole #2',
    class: 'utility_pole',
    subtype: 'utility',
    coordinates: [{ lat: 33.7892, lng: -117.8677 }]
  },
  {
    id: 'POL_3',
    name: 'Utility Pole #3',
    class: 'utility_pole',
    subtype: 'utility',
    coordinates: [{ lat: 33.7872, lng: -117.8677 }]
  },
  // Power lines (conductors)
  {
    id: 'LINE_SUB_T1',
    name: 'Sub W to Tower 1 Conductors',
    class: 'power_line',
    subtype: 'power',
    coordinates: [
      { lat: 33.7932, lng: -117.8677 },
      { lat: 33.7947, lng: -117.8615 }
    ]
  },
  {
    id: 'LINE_T1_T2',
    name: 'Tower 1 to Tower 2 Conductors',
    class: 'power_line',
    subtype: 'power',
    coordinates: [
      { lat: 33.7947, lng: -117.8615 },
      { lat: 33.7964, lng: -117.8550 }
    ]
  },
  {
    id: 'LINE_T2_T3',
    name: 'Tower 2 to Tower 3 Conductors',
    class: 'power_line',
    subtype: 'power',
    coordinates: [
      { lat: 33.7964, lng: -117.8550 },
      { lat: 33.7981, lng: -117.8485 }
    ]
  },
  {
    id: 'LINE_T3_T4',
    name: 'Tower 3 to Tower 4 Conductors',
    class: 'power_line',
    subtype: 'power',
    coordinates: [
      { lat: 33.7981, lng: -117.8485 },
      { lat: 33.7996, lng: -117.8420 }
    ]
  },
  {
    id: 'LINE_T4_SUB',
    name: 'Tower 4 to Sub E Conductors',
    class: 'power_line',
    subtype: 'power',
    coordinates: [
      { lat: 33.7996, lng: -117.8420 },
      { lat: 33.8010, lng: -117.8360 }
    ]
  },
  // Cables
  {
    id: 'CABLE_SUB_P1',
    name: 'Sub W to Pole 1 Distribution',
    class: 'cable',
    subtype: 'utility',
    coordinates: [
      { lat: 33.7932, lng: -117.8677 },
      { lat: 33.7912, lng: -117.8677 }
    ]
  },
  {
    id: 'CABLE_P1_P2',
    name: 'Pole 1 to Pole 2 Distribution',
    class: 'cable',
    subtype: 'utility',
    coordinates: [
      { lat: 33.7912, lng: -117.8677 },
      { lat: 33.7892, lng: -117.8677 }
    ]
  },
  {
    id: 'CABLE_P2_P3',
    name: 'Pole 2 to Pole 3 Distribution',
    class: 'cable',
    subtype: 'utility',
    coordinates: [
      { lat: 33.7892, lng: -117.8677 },
      { lat: 33.7872, lng: -117.8677 }
    ]
  }
];

// Anchor point near center of Orange, CA
const ANCHOR_LAT = 33.796;
const ANCHOR_LNG = -117.863;

@Component({
  selector: 'app-spatial-view',
  standalone: true,
  imports: [CommonModule, MatIconModule],
  template: `
    <div class="w-full h-full relative" id="spatial-root-element">
      <!-- 3D Spatial Canvas Holder -->
      <div #canvasHolder class="w-full h-full min-h-[400px] overflow-hidden"></div>
      
      <!-- Floating HUD/Tooltip Overlay -->
      @if (hoveredAssetName(); as name) {
        <div class="absolute bottom-4 left-4 p-4 bg-gray-950/90 border border-[#4f98a3]/30 rounded-xl backdrop-blur-md shadow-2xl z-20 pointer-events-none max-w-sm transition-all duration-200">
          <div class="text-[9px] text-[#4f98a3] uppercase font-mono font-bold tracking-wider mb-1">
            {{ hoveredAssetClass() }} • {{ hoveredAssetSubtype() }}
          </div>
          
          <div class="text-white text-sm font-bold truncate">{{ name }}</div>
          <div class="text-[10px] text-gray-500 font-mono mt-0.5">ID: {{ hoveredAssetId() }}</div>
          
          <!-- Solved telemetry if powerflow converges -->
          @if (solvedTelemetry(); as tel) {
            <div class="pt-2 border-t border-gray-800 space-y-1.5 mt-2 font-mono text-[11px]">
              @if (tel.type === 'bus') {
                @if (tel.vm_a !== undefined) {
                  <!-- Three-Phase voltages -->
                  <div class="text-[8px] text-[#4f98a3] uppercase font-bold tracking-wider mb-1">Phase Voltages</div>
                  <div class="grid grid-cols-3 gap-2">
                    <div>
                      <div class="text-[7px] text-gray-500 uppercase">Phase A</div>
                      <div class="text-white font-bold">{{ tel.vm_a.toFixed(3) }} pu</div>
                    </div>
                    <div>
                      <div class="text-[7px] text-gray-500 uppercase">Phase B</div>
                      <div class="text-white font-bold">{{ tel.vm_b?.toFixed(3) }} pu</div>
                    </div>
                    <div>
                      <div class="text-[7px] text-gray-500 uppercase">Phase C</div>
                      <div class="text-white font-bold">{{ tel.vm_c?.toFixed(3) }} pu</div>
                    </div>
                  </div>
                  @if (tel.imbalance_percent !== undefined) {
                    <div class="text-gray-400 mt-1.5 pt-1.5 border-t border-gray-800/60">
                      Imbalance: <span class="text-white font-bold">{{ tel.imbalance_percent.toFixed(2) }}%</span>
                    </div>
                  }
                } @else {
                  <!-- Standard voltage -->
                  <div class="flex justify-between">
                    <span class="text-gray-400">Voltage:</span>
                    <span class="text-white font-bold">{{ tel.v_mag?.toFixed(3) }} pu</span>
                  </div>
                  <div class="flex justify-between">
                    <span class="text-gray-400">Angle:</span>
                    <span class="text-white font-bold">{{ tel.v_ang?.toFixed(2) }}°</span>
                  </div>
                }
              } @else if (tel.type === 'line') {
                <div class="flex justify-between">
                  <span class="text-gray-400">Active Flow:</span>
                  <span class="text-white font-bold">{{ tel.p_flow?.toFixed(2) }} MW</span>
                </div>
                <div class="flex justify-between">
                  <span class="text-gray-400">Reactive Flow:</span>
                  <span class="text-white font-bold">{{ tel.q_flow?.toFixed(2) }} MVAr</span>
                </div>
                @if (tel.loading_percent !== undefined) {
                  <div class="flex justify-between border-t border-gray-800/60 pt-1.5">
                    <span class="text-gray-400">Thermal Loading:</span>
                    <span class="font-bold" [style.color]="loadingTelemetryColor(tel.loading_percent)">{{ tel.loading_percent.toFixed(1) }}%</span>
                  </div>
                }
              } @else if (tel.type === 'transformer') {
                <div class="flex justify-between">
                  <span class="text-gray-400">Active Flow:</span>
                  <span class="text-white font-bold">{{ tel.p_flow?.toFixed(2) }} MW</span>
                </div>
                <div class="flex justify-between">
                  <span class="text-gray-400">Reactive Flow:</span>
                  <span class="text-white font-bold">{{ tel.q_flow?.toFixed(2) }} MVAr</span>
                </div>
                @if (tel.loading_percent !== undefined) {
                  <div class="flex justify-between border-t border-gray-800/60 pt-1.5">
                    <span class="text-gray-400">Loading:</span>
                    <span class="font-bold" [style.color]="loadingTelemetryColor(tel.loading_percent)">{{ tel.loading_percent.toFixed(1) }}%</span>
                  </div>
                }
              }
            </div>
          }
        </div>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class SpatialViewComponent implements OnInit, OnDestroy {
  @ViewChild('canvasHolder', { static: true }) canvasHolder!: ElementRef<HTMLDivElement>;

  gridState = inject(GridStateService);
  heatmapMode = input<HeatmapMode>('off');

  normalizedProject = computed<Project | null>(() => {
    const project = this.gridState.activeProject();
    if (!project) return null;
    if (!project.data || !Array.isArray(project.data.buses)) return project;

    // Fast check: if no coordinate is out of bounds, return project directly
    let outOfBounds = false;
    for (const b of project.data.buses) {
      if (b && b.lat !== undefined && b.lat !== null && b.lng !== undefined && b.lng !== null) {
        if (b.lat < -90 || b.lat > 90 || b.lng < -180 || b.lng > 180) {
          outOfBounds = true;
          break;
        }
      }
    }

    if (!outOfBounds) {
      return project;
    }

    // Deep clone project and map coordinates
    try {
      const cloned = JSON.parse(JSON.stringify(project)) as Project;
      const buses = cloned.data?.buses || [];
      const busesWithGeo = buses.filter(
        (bus): bus is typeof bus & { lat: number; lng: number } =>
          bus.lat !== undefined && bus.lat !== null && bus.lng !== undefined && bus.lng !== null,
      );
      if (busesWithGeo.length > 0) {
        const minRawLat = Math.min(...busesWithGeo.map(bus => bus.lat));
        const maxRawLat = Math.max(...busesWithGeo.map(bus => bus.lat));
        const minRawLng = Math.min(...busesWithGeo.map(bus => bus.lng));
        const maxRawLng = Math.max(...busesWithGeo.map(bus => bus.lng));

        const latSpan = (maxRawLat - minRawLat) || 1.0;
        const lngSpan = (maxRawLng - minRawLng) || 1.0;

        // Scale to Stanford/Silicon Valley range: lat [37.4, 37.45], lng [-122.2, -122.15]
        buses.forEach(b => {
          if (b && b.lat !== undefined && b.lat !== null && b.lng !== undefined && b.lng !== null) {
            b.lat = 37.4 + ((b.lat - minRawLat) / latSpan) * 0.05;
            b.lng = -122.2 + ((b.lng - minRawLng) / lngSpan) * 0.05;
          }
        });

        if (Array.isArray(cloned.data?.lines)) {
          cloned.data.lines.forEach(line => {
            if (line && line.coordinates && line.coordinates.length >= 2) {
              line.coordinates.forEach(pt => {
                if (pt && pt.lat !== undefined && pt.lat !== null && pt.lng !== undefined && pt.lng !== null) {
                  pt.lat = 37.4 + ((pt.lat - minRawLat) / latSpan) * 0.05;
                  pt.lng = -122.2 + ((pt.lng - minRawLng) / lngSpan) * 0.05;
                }
              });
            }
          });
        }
        
        if (Array.isArray(cloned.data?.transformers)) {
          cloned.data.transformers.forEach(tf => {
            if (tf && tf.coordinates && tf.coordinates.length >= 2) {
              tf.coordinates.forEach(pt => {
                if (pt && pt.lat !== undefined && pt.lat !== null && pt.lng !== undefined && pt.lng !== null) {
                  pt.lat = 37.4 + ((pt.lat - minRawLat) / latSpan) * 0.05;
                  pt.lng = -122.2 + ((pt.lng - minRawLng) / lngSpan) * 0.05;
                }
              });
            }
          });
        }
      }

      return cloned as Project;
    } catch (e) {
      console.error('Failed to normalize project coordinates:', e);
      return project;
    }
  });

  private voltageThicknessDomain = computed(() => createVoltageThicknessDomain(
    this.normalizedProject()?.data?.buses.map(bus => bus.base_kv) ?? [],
  ));

  constructor() {
    effect(() => {
      const activeProj = this.normalizedProject();
      this.heatmapMode();
      if (activeProj && this.scene && this.rootGroup) {
        this.rebuildModel();
      }
    });
  }

  // Hover states
  hoveredAssetName = signal<string | null>(null);
  hoveredAssetClass = signal<string | null>(null);
  hoveredAssetSubtype = signal<string | null>(null);
  hoveredAssetId = signal<string | null>(null);

  isThreePhaseGrid(): boolean {
    const project = this.normalizedProject();
    if (!project) return false;
    return (project.id || '').toLowerCase().includes('p3') || 
           (project.id || '').toLowerCase().includes('threephase') ||
           (project.id || '').toLowerCase().includes('3phase') ||
           (project.id || '').toLowerCase().includes('ieee123') ||
           (project.id || '').toLowerCase().includes('ieee9500') ||
           (project.data?.buses || []).some(bus => bus.vm_a !== undefined);
  }

  solvedTelemetry() {
    const project = this.normalizedProject();
    if (!project || !project.data) return null;
    const id = this.hoveredAssetId();
    if (!id) return null;

    if (id.startsWith('BUS_') || id.startsWith('three_phase_bus') || id.startsWith('SUB_')) {
      // Find the corresponding bus
      let bus = (project.data.buses || []).find(b => b.id === id);
      if (!bus && id.startsWith('SUB_')) {
        const cleanSubName = id.substring(4).replace(/_/g, ' ').toLowerCase();
        bus = (project.data.buses || []).find(b => (b.substation_name || b.name || '').toLowerCase() === cleanSubName);
      }
      if (bus) {
        const isSolved = bus.v_mag !== undefined || bus.vm_a !== undefined;
        if (isSolved) {
          return {
            type: 'bus',
            v_mag: bus.v_mag ?? 1.0,
            v_ang: bus.v_ang ?? 0.0,
            vm_a: bus.vm_a,
            vm_b: bus.vm_b,
            vm_c: bus.vm_c,
            imbalance_percent: bus.imbalance_percent
          };
        }
      }
    }

    const line = (project.data.lines || []).find(candidate => candidate.id === id);
    if (line && (line.solved_p_flow !== undefined || line.solved_loading_percent !== undefined)) {
      return {
        type: 'line',
        p_flow: line.solved_p_flow,
        q_flow: line.solved_q_flow,
        loading_percent: line.solved_loading_percent,
      };
    }

    const transformer = (project.data.transformers || []).find(candidate => candidate.id === id);
    if (transformer && (transformer.solved_p_flow !== undefined || transformer.solved_loading_percent !== undefined)) {
      return {
        type: 'transformer',
        p_flow: transformer.solved_p_flow,
        q_flow: transformer.solved_q_flow,
        loading_percent: transformer.solved_loading_percent,
      };
    }
    return null;
  }

  loadingTelemetryColor(value: number): string {
    return heatmapColor('line', value);
  }

  // Legend visibility state
  legendExpanded = signal<boolean>(true);

  // Basemap selector states
  mapInitialized = signal<boolean>(false);
  mapHeading = signal<number>(40);
  isFullscreen = signal<boolean>(false);
  isStreetViewActive = signal<boolean>(false);

  // Map and ThreeJS instances
  private map: GoogleMapInstance | null = null;
  private webglOverlay: WebGLOverlayViewInstance | null = null;
  private scene!: THREE.Scene;
  private camera!: THREE.PerspectiveCamera;
  private renderer: THREE.WebGLRenderer | null = null;
  private controls: OrbitControls | null = null;
  private animationFrameId: number | null = null;
  private rootGroup!: THREE.Group;
  private contentGroup!: THREE.Group;
  private raycaster = new THREE.Raycaster();
  private mouse = new THREE.Vector2();
  private resizeObserver: ResizeObserver | null = null;
  private resizeTimeoutId: ReturnType<typeof setTimeout> | null = null;
  private initTimeoutId: ReturnType<typeof setTimeout> | null = null;
  private destroyed = false;

  // Animation assets
  private pulseObjects: THREE.Mesh[] = [];
  private conductorPulses: ConductorPulse[] = [];
  private warningLights: THREE.Mesh[] = [];
  private hoverableMeshesMap = new Map<THREE.Object3D, InfrastructureAsset>();
  private isWebGLActive = false;

  ngOnInit() {
    this.destroyed = false;
    // Delay initialization slightly to ensure container is fully dimensioned
    this.initTimeoutId = setTimeout(() => {
      this.initTimeoutId = null;
      void this.initView();
    }, 150);

    if (typeof document !== 'undefined') {
      document.addEventListener('fullscreenchange', this.onFullscreenChange);
    }
  }

  ngOnDestroy() {
    this.destroyed = true;
    if (this.initTimeoutId) {
      clearTimeout(this.initTimeoutId);
      this.initTimeoutId = null;
    }
    if (this.animationFrameId !== null) {
      cancelAnimationFrame(this.animationFrameId);
      this.animationFrameId = null;
    }
    if (this.webglOverlay) {
      try {
        this.webglOverlay.setMap(null);
      } catch (err) {
        console.warn('Error clearing WebGL overlay during teardown:', err);
      }
      this.webglOverlay = null;
    }
    if (this.renderer) {
      this.renderer.dispose();
      this.renderer = null;
    }
    if (this.controls) {
      this.controls.dispose();
      this.controls = null;
    }
    if (this.resizeTimeoutId) {
      clearTimeout(this.resizeTimeoutId);
      this.resizeTimeoutId = null;
    }
    this.clearRootGroup();
    this.map = null;
    this.conductorPulses = [];
    if (typeof document !== 'undefined') {
      document.removeEventListener('fullscreenchange', this.onFullscreenChange);
    }
    this.removeEventListeners();
  }

  private async initView() {
    let key = this.getGoogleMapsKey();

    // Fetch browser runtime config first, then the static mobile config generated
    // by scripts/cap-sync.sh when the app is running from a Capacitor origin.
    if (!key || key === 'YOUR_API_KEY' || key.length <= 10) {
      for (const configUrl of ['/api/v1/config', '/runtime-config.json']) {
        try {
          const response = await fetch(configUrl);
          if (response.ok) {
            const config = await response.json() as { GOOGLE_MAPS_PLATFORM_KEY?: unknown };
            if (typeof config.GOOGLE_MAPS_PLATFORM_KEY === 'string' && config.GOOGLE_MAPS_PLATFORM_KEY.length > 10) {
              key = config.GOOGLE_MAPS_PLATFORM_KEY;
              const customWindow = window as unknown as Record<string, string>;
              customWindow['GOOGLE_MAPS_PLATFORM_KEY'] = key;
              break;
            }
          }
        } catch (err) {
          console.warn(`Map configuration was unavailable from ${configUrl}:`, err);
        }
      }
    }

    if (this.destroyed) return;

    const hasValidKey = Boolean(key) && key !== 'YOUR_API_KEY' && key.length > 10;

    if (hasValidKey) {
      await this.loadGoogleMapsAndRender(key);
    } else {
      this.renderInteractiveThreeJSStandalone();
    }

    if (!this.destroyed) {
      this.setupResizeObserver();
    }
  }

  private getGoogleMapsKey(): string {
    const customWindow = window as unknown as Record<string, string | Record<string, Record<string, string>>>;
    const runtime = globalThis as typeof globalThis & {
      process?: { env?: Record<string, string | undefined> };
    };
    const processKey = runtime.process?.env?.['GOOGLE_MAPS_PLATFORM_KEY'] ?? '';
    return processKey || (customWindow['GOOGLE_MAPS_PLATFORM_KEY'] as string) || '';
  }

  /**
   * Loads the Google Maps JS SDK dynamically and embeds inside WebGLOverlayView
   */
  private async loadGoogleMapsAndRender(key: string) {
    if (typeof window === 'undefined' || this.destroyed) return;

    const customWindow = window as unknown as { google?: { maps?: Record<string, unknown> } };
    if (customWindow.google?.maps?.['importLibrary']) {
      await this.initializeGoogleMap();
      return;
    }

    try {
      await loadGoogleMapsApi(key);

      if (!this.destroyed) {
        await this.initializeGoogleMap();
      }
    } catch (err) {
      console.error('Failed to load Google Maps; using standalone 3D view:', err);
      if (!this.destroyed) {
        this.renderInteractiveThreeJSStandalone();
      }
    }
  }

  private async initializeGoogleMap() {
    if (this.destroyed) return;
    // 0. Clean up previous map and overlay instances if they exist
    if (this.webglOverlay) {
      try {
        this.webglOverlay.setMap(null);
      } catch (e) {
        console.warn('Error clearing WebGL overlay during re-init:', e);
      }
      this.webglOverlay = null;
    }
    this.map = null;

    const container = this.canvasHolder.nativeElement;
    container.innerHTML = '';

    const mapElement = document.createElement('div');
    mapElement.style.width = '100%';
    mapElement.style.height = '100%';
    container.appendChild(mapElement);

    // Use user-specified Map ID: 1b10a91fa2c97df36bad631b
    const mapId = '1b10a91fa2c97df36bad631b';

    // Create the Vector Google Map centered dynamically
    const anchor = this.getAnchor();
    const mapOptions = {
      center: { lat: anchor.lat, lng: anchor.lng },
      zoom: anchor.zoom,
      heading: 40,
      tilt: 55,
      mapId: mapId, 
      mapTypeId: 'roadmap',
      renderingType: 'VECTOR', // Force vector map mode for WebGLOverlayView support
      disableDefaultUI: true,
      backgroundColor: '#0F1216'
    };

    try {
      const customWindow = window as unknown as { google?: { maps?: GoogleMapsAPI } };
      if (!customWindow.google?.maps?.importLibrary) {
        throw new Error('Google Maps JS API is not loaded or does not support importLibrary');
      }

      // Dynamic asynchronous library loading
      const { Map, WebGLOverlayView } = await customWindow.google.maps.importLibrary("maps");

      this.map = new Map(mapElement, mapOptions);

      // Set initial heading and sync when rotated
      this.mapHeading.set(40);
      this.map.addListener('heading_changed', () => {
        this.mapHeading.set(this.map?.getHeading() || 0);
      });

      // Sync street view active state
      if (typeof this.map.getStreetView === 'function') {
        const panorama = this.map.getStreetView();
        if (panorama) {
          panorama.addListener('visible_changed', () => {
            this.isStreetViewActive.set(panorama.getVisible());
          });
        }
      }

      // Initialize ThreeJS Components
      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera();

      // Lighting setup
      const ambientLight = new THREE.AmbientLight(0xffffff, 0.9);
      this.scene.add(ambientLight);

      const dirLight = new THREE.DirectionalLight(0xffffff, 0.7);
      dirLight.position.set(200, 400, 200);
      this.scene.add(dirLight);

      // Create Root Group
      this.rootGroup = new THREE.Group();
      this.scene.add(this.rootGroup);

      // Set WebGL active flag before model building so contentGroup gets the correct rotation
      this.isWebGLActive = true;

      // Build the procedurally constructed grid model inside rootGroup
      this.buildGeospatialGridModel();

      // Attach WebGLOverlayView
      this.webglOverlay = new WebGLOverlayView();

      this.webglOverlay.onAdd = () => {
        this.isWebGLActive = true;
      };

    this.webglOverlay.onContextRestored = ({ gl }: { gl: WebGLRenderingContext }) => {
      this.renderer = new THREE.WebGLRenderer({
        canvas: gl.canvas as HTMLCanvasElement,
        context: gl,
        antialias: true
      });
      this.renderer.autoClear = false;
      this.renderer.shadowMap.enabled = true;
    };

    this.webglOverlay.onDraw = ({ transformer }: { transformer: GoogleMapTransformer }) => {
      if (this.destroyed) return;
      try {
        // Defensive guard against missing WebGL projection methods in certain configurations / fallbacks
        if (!transformer || typeof transformer.fromLatLngAltitude !== 'function') {
          throw new Error('Required WebGL projection methods are not available on the transformer.');
        }

        // 1. Update Camera Projection from Google Maps coordinates
        // Following the maps-platform-101-webgl codelab pattern: setting camera projectionMatrix directly using fromLatLngAltitude at the anchor coordinate
        const anchor = this.getAnchor();
        const matrix = transformer.fromLatLngAltitude({
          lat: anchor.lat,
          lng: anchor.lng,
          altitude: 0
        });
        if (!matrix || matrix.length < 16) {
          throw new Error('Invalid view projection matrix returned.');
        }
        this.camera.projectionMatrix.fromArray(matrix);

        // 2. Position our root scene anchor group relative to the origin (0, 0, 0)
        // Since fromLatLngAltitude has the anchor as origin, (0,0,0) in Three.js corresponds exactly to the anchor coords!
        this.rootGroup.matrixAutoUpdate = true;
        this.rootGroup.position.set(0, 0, 0);
        this.rootGroup.rotation.set(0, 0, 0);
        this.rootGroup.scale.set(1, 1, 1);
        this.rootGroup.updateMatrix();
      } catch (err) {
        console.warn('Google Maps WebGL projection failed:', err);
        return;
      }

      // 3. Update animations
      const time = Date.now() * 0.001;
      
      // Pulsing conductors animation
      this.pulseObjects.forEach((p, idx) => {
        p.position.y = Math.sin(time * 3 + idx) * 0.5;
        const mat = p.material as THREE.MeshBasicMaterial;
        if (mat) {
          mat.opacity = 0.5 + Math.sin(time * 6 + idx) * 0.5;
        }
      });

      this.updateConductorPulses();

      // Red tower warning beacon strobe
      this.warningLights.forEach((beacon) => {
        const mat = beacon.material as THREE.MeshBasicMaterial;
        if (mat) {
          mat.opacity = (Math.floor(time * 2) % 2 === 0) ? 1.0 : 0.1;
        }
      });

      // 4. Draw using standard ThreeJS
      const gl = this.renderer?.getContext();
      if (gl) {
        gl.clear(gl.DEPTH_BUFFER_BIT);
      }
      this.renderer?.resetState();
      this.renderer?.render(this.scene, this.camera);

      // Request next frame
      this.webglOverlay?.requestRedraw();
    };

    this.webglOverlay.setMap(this.map);

    // Enable Raycasting on Map Canvas click/move
    this.setupMapRaycasting(mapElement);
    this.setupMapCameraControls(mapElement);
    
    // Set map initialized state for basemap selector
    this.mapInitialized.set(true);
    } catch (err) {
      console.error('Failed to initialize Google Map using dynamic loading:', err);
      if (!this.destroyed) {
        this.renderInteractiveThreeJSStandalone();
      }
    }
  }



  /**
   * Generates a completely interactive, standalone 3D Grid Workspace
   * using a beautiful futuristic space/cyber grid when Google Maps Key is missing.
   */
  private renderInteractiveThreeJSStandalone() {
    if (this.destroyed) return;
    const container = this.canvasHolder.nativeElement;
    container.innerHTML = '';

    // Create standard scene
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color('#0A0C0E');
    this.scene.fog = new THREE.FogExp2('#0A0C0E', 0.0015);

    // Setup camera
    const aspect = container.clientWidth / Math.max(container.clientHeight, 1);
    this.camera = new THREE.PerspectiveCamera(45, aspect, 1, 3000);
    this.camera.position.set(0, 180, 280);

    // Setup renderer
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setSize(container.clientWidth, container.clientHeight);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    container.appendChild(this.renderer.domElement);

    // Orbit controls
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.05;
    this.controls.maxPolarAngle = Math.PI / 2.1; // Limit below ground plane
    this.controls.minDistance = 20;
    this.controls.maxDistance = 1000;
    this.controls.mouseButtons = {
      LEFT: THREE.MOUSE.PAN,
      MIDDLE: THREE.MOUSE.DOLLY,
      RIGHT: THREE.MOUSE.ROTATE
    };

    // Add ambient and directional lighting
    const ambientLight = new THREE.AmbientLight(0xffffff, 0.4);
    this.scene.add(ambientLight);

    const dirLight = new THREE.DirectionalLight(0x4f98a3, 1.2);
    dirLight.position.set(150, 300, 100);
    dirLight.castShadow = true;
    this.scene.add(dirLight);

    const pointLight = new THREE.PointLight(0x22dae3, 1, 300);
    pointLight.position.set(0, 50, 0);
    this.scene.add(pointLight);

    // Floor Grid - Futuristic Neon Grid
    const gridHelper = new THREE.GridHelper(1000, 100, '#4f98a3', '#1C242E');
    gridHelper.position.y = -0.1;
    this.scene.add(gridHelper);

    // Radial coordinate rings
    const ringGeo = new THREE.RingGeometry(180, 181, 64);
    const ringMat = new THREE.MeshBasicMaterial({ color: '#4f98a3', side: THREE.DoubleSide, opacity: 0.15, transparent: true });
    const ring1 = new THREE.Mesh(ringGeo, ringMat);
    ring1.rotation.x = Math.PI / 2;
    this.scene.add(ring1);

    const ringGeo2 = new THREE.RingGeometry(350, 351, 64);
    const ring2 = new THREE.Mesh(ringGeo2, ringMat);
    ring2.rotation.x = Math.PI / 2;
    this.scene.add(ring2);

    // Root Group
    this.rootGroup = new THREE.Group();
    this.scene.add(this.rootGroup);

    // Set WebGL active flag to false for standalone rendering
    this.isWebGLActive = false;

    // Build model
    this.buildGeospatialGridModel();
    this.fitStandaloneCameraToModel();

    // Event listeners
    window.addEventListener('resize', this.onWindowResize);
    this.renderer.domElement.addEventListener('mousemove', this.onMouseMove);

    // Render loop
    const animate = () => {
      if (this.destroyed) return;
      this.animationFrameId = requestAnimationFrame(animate);

      // Update Controls
      this.controls?.update();

      // Update camera orientation/heading signal in standalone mode
      if (this.camera && !this.isWebGLActive) {
        const dir = new THREE.Vector3();
        this.camera.getWorldDirection(dir);
        // Compute angle in degrees relative to standard target facing
        const angle = Math.atan2(dir.x, -dir.z) * (180 / Math.PI);
        this.mapHeading.set(angle);
      }

      // Animations
      const time = Date.now() * 0.001;

      // Pulse electrons along lines
      this.pulseObjects.forEach((p, idx) => {
        p.position.y = Math.sin(time * 3 + idx) * 0.5;
        const mat = p.material as THREE.MeshBasicMaterial;
        if (mat) {
          mat.opacity = 0.5 + Math.sin(time * 6 + idx) * 0.5;
        }
      });

      this.updateConductorPulses();

      // Flashing tower warning beacons
      this.warningLights.forEach((beacon) => {
        const mat = beacon.material as THREE.MeshBasicMaterial;
        if (mat) {
          mat.opacity = (Math.floor(time * 2) % 2 === 0) ? 1.0 : 0.1;
        }
      });

      // Render
      this.renderer?.render(this.scene, this.camera);
    };

    animate();
  }

  private fitStandaloneCameraToModel() {
    if (!this.camera || !this.controls || !this.rootGroup) return;

    this.rootGroup.updateMatrixWorld(true);
    const bounds = new THREE.Box3().setFromObject(this.rootGroup);
    if (bounds.isEmpty()) return;

    const center = bounds.getCenter(new THREE.Vector3());
    const size = bounds.getSize(new THREE.Vector3());
    const radius = Math.max(size.length() / 2, 40);
    const verticalFov = THREE.MathUtils.degToRad(this.camera.fov);
    const horizontalFov = 2 * Math.atan(Math.tan(verticalFov / 2) * Math.max(this.camera.aspect, 0.1));
    const limitingFov = Math.min(verticalFov, horizontalFov);
    const distance = (radius / Math.sin(limitingFov / 2)) * 1.15;
    const viewDirection = new THREE.Vector3(0, 0.65, 1).normalize();

    this.controls.target.copy(center);
    this.camera.position.copy(center).addScaledVector(viewDirection, distance);
    this.camera.near = Math.max(0.5, distance / 10000);
    this.camera.far = Math.max(3000, distance + radius * 4);
    this.camera.updateProjectionMatrix();
    this.controls.minDistance = Math.max(10, radius * 0.02);
    this.controls.maxDistance = Math.max(1000, distance * 4);
    this.controls.update();

    if (this.scene.fog instanceof THREE.FogExp2) {
      this.scene.fog.density = Math.min(0.0015, 1.5 / Math.max(distance * 4, 1000));
    }
  }

  private updateConductorPulses() {
    this.conductorPulses.forEach(pulse => {
      pulse.progress = (pulse.progress + pulse.speed) % 1;
      pulse.mesh.position.copy(pulse.curve.getPoint(pulse.progress));
    });
  }

  private getAnchor() {
    const project = this.normalizedProject();
    if (!project || !project.data) return { lat: ANCHOR_LAT, lng: ANCHOR_LNG, zoom: 15.5 };
    if (project.id === 'HAWAII_GRID') {
      return { lat: 21.43, lng: -157.92, zoom: 11 };
    }
    if (project.id === 'WEST_COAST_GRID') {
      return { lat: ANCHOR_LAT, lng: ANCHOR_LNG, zoom: 15.5 };
    }
    // Calculate geographic center from buses for any custom/imported regional grids (e.g., IEEE grids)
    const buses = project.data.buses || [];
    const busesWithGeo = buses.filter(b => b && b.lat !== undefined && b.lat !== null && b.lng !== undefined && b.lng !== null);
    if (busesWithGeo.length > 0) {
      let sumLat = 0;
      let sumLng = 0;
      let minLat = 90;
      let maxLat = -90;
      let minLng = 180;
      let maxLng = -180;
      busesWithGeo.forEach(b => {
        sumLat += b.lat!;
        sumLng += b.lng!;
        if (b.lat! < minLat) minLat = b.lat!;
        if (b.lat! > maxLat) maxLat = b.lat!;
        if (b.lng! < minLng) minLng = b.lng!;
        if (b.lng! > maxLng) maxLng = b.lng!;
      });
      const avgLat = sumLat / busesWithGeo.length;
      const avgLng = sumLng / busesWithGeo.length;

      // Fit zoom dynamically based on spatial footprint span
      const latDiff = Math.abs(maxLat - minLat);
      const lngDiff = Math.abs(maxLng - minLng);
      const maxSpan = Math.max(latDiff, lngDiff);
      
      let zoom = 15.5;
      if (maxSpan > 2.0) zoom = 7.5;
      else if (maxSpan > 1.0) zoom = 9;
      else if (maxSpan > 0.4) zoom = 10;
      else if (maxSpan > 0.15) zoom = 11.5;
      else if (maxSpan > 0.05) zoom = 13;
      else if (maxSpan > 0.02) zoom = 14;

      return { lat: avgLat, lng: avgLng, zoom };
    }
    return { lat: ANCHOR_LAT, lng: ANCHOR_LNG, zoom: 15.5 };
  }

  private mapMetersPerPixelAtAnchor(): number {
    const anchor = this.getAnchor();
    const latitudeScale = Math.cos(anchor.lat * Math.PI / 180);
    const metersPerPixel = WEB_MERCATOR_METERS_PER_PIXEL_AT_EQUATOR *
      latitudeScale / Math.pow(2, anchor.zoom);
    return Number.isFinite(metersPerPixel) && metersPerPixel > 0
      ? metersPerPixel
      : 1;
  }

  private getAssets(): InfrastructureAsset[] {
    const project = this.normalizedProject();
    if (!project) {
      return ORANGE_ASSETS.map(asset => this.withVoltageMetadata(asset, null));
    }

    if (project.id === 'WEST_COAST_GRID') {
      let busIndex = 0;
      let lineIndex = 0;
      let transformerIndex = 0;
      return ORANGE_ASSETS.map(asset => {
        if (asset.class === 'substation' && project.data.buses.length > 0) {
          const bus = project.data.buses[busIndex % project.data.buses.length];
          busIndex += 1;
          return this.withVoltageMetadata(
            { ...asset, heatmapValue: worstVoltageMetric(bus) ?? undefined },
            bus.base_kv,
          );
        }
        if ((asset.class === 'power_line' || asset.class === 'cable') && project.data.lines.length > 0) {
          const line = project.data.lines[lineIndex % project.data.lines.length];
          lineIndex += 1;
          return this.withVoltageMetadata(
            { ...asset, id: line.id, heatmapValue: finiteMetric(line.solved_loading_percent) ?? undefined },
            this.getLineNominalKv(line.from_bus, line.to_bus, project),
          );
        }
        if (asset.class === 'transformer' && project.data.transformers.length > 0) {
          const transformer = project.data.transformers[transformerIndex % project.data.transformers.length];
          transformerIndex += 1;
          return this.withVoltageMetadata(
            {
              ...asset,
              id: transformer.id,
              heatmapValue: finiteMetric(transformer.solved_loading_percent) ?? undefined,
            },
            null,
          );
        }
        return this.withVoltageMetadata({ ...asset }, null);
      });
    }

    const assets: InfrastructureAsset[] = [];
    if (!project.data) return assets;

    const buses = project.data.buses || [];
    const lines = project.data.lines || [];
    const generators = project.data.generators || [];
    const transformers = project.data.transformers || [];

    // 1. Group buses by substation or create substation for unique names
    const substationsMap = new Map<string, {
      lat: number;
      lng: number;
      heatmapValues: number[];
      nominalKvValues: number[];
    }>();
    buses.forEach(bus => {
      if (bus && bus.lat !== undefined && bus.lat !== null && bus.lng !== undefined && bus.lng !== null) {
        const name = bus.substation_name || bus.name;
        const entry = substationsMap.get(name) ?? {
          lat: bus.lat,
          lng: bus.lng,
          heatmapValues: [],
          nominalKvValues: [],
        };
        const voltage = worstVoltageMetric(bus);
        if (voltage !== null) entry.heatmapValues.push(voltage);
        if (Number.isFinite(bus.base_kv) && bus.base_kv > 0) {
          entry.nominalKvValues.push(bus.base_kv);
        }
        substationsMap.set(name, entry);
      }
    });

    substationsMap.forEach((coords, name) => {
      assets.push(this.withVoltageMetadata({
        id: `SUB_${name.replace(/\s+/g, '_')}`,
        name: `${name} Substation`,
        class: 'substation',
        subtype: 'transmission',
        coordinates: [{ lat: coords.lat, lng: coords.lng }],
        heatmapValue: coords.heatmapValues.reduce<number | undefined>((worst, value) => {
          if (worst === undefined) return value;
          return Math.abs(value - 1) > Math.abs(worst - 1) ? value : worst;
        }, undefined),
      }, coords.nominalKvValues.length > 0 ? Math.max(...coords.nominalKvValues) : null));
    });

    // 2. Add Generators
    generators.forEach(gen => {
      if (gen) {
        const bus = buses.find(b => b && b.id === gen.bus_id);
        if (bus && bus.lat !== undefined && bus.lat !== null && bus.lng !== undefined && bus.lng !== null) {
          assets.push({
            id: gen.id,
            name: gen.name,
            class: 'generator',
            subtype: 'generation',
            coordinates: [{ lat: bus.lat, lng: bus.lng }]
          });
        }
      }
    });

    // 3. Add Lines as power lines/conductors!
    lines.forEach(line => {
      if (line) {
        const fromBus = buses.find(b => b && b.id === line.from_bus);
        const toBus = buses.find(b => b && b.id === line.to_bus);
        
        let coords = line.coordinates;
        if (!coords && fromBus && toBus && fromBus.lat !== undefined && fromBus.lat !== null && fromBus.lng !== undefined && fromBus.lng !== null && toBus.lat !== undefined && toBus.lat !== null && toBus.lng !== undefined && toBus.lng !== null) {
          coords = [
            { lat: fromBus.lat, lng: fromBus.lng },
            { lat: toBus.lat, lng: toBus.lng }
          ];
        }
        
        if (coords && coords.length >= 2) {
          assets.push(this.withVoltageMetadata({
            id: line.id,
            name: line.name,
            class: 'power_line',
            subtype: 'power',
            coordinates: coords,
            heatmapValue: finiteMetric(line.solved_loading_percent) ?? undefined,
          }, this.getLineNominalKv(line.from_bus, line.to_bus, project)));
        }
      }
    });

    // 4. Add Transformers
    transformers.forEach(tf => {
      if (tf) {
        const fromBus = buses.find(b => b && b.id === tf.from_bus);
        const toBus = buses.find(b => b && b.id === tf.to_bus);
        
        let coords = tf.coordinates;
        if (!coords && fromBus && toBus && fromBus.lat !== undefined && fromBus.lat !== null && fromBus.lng !== undefined && fromBus.lng !== null && toBus.lat !== undefined && toBus.lat !== null && toBus.lng !== undefined && toBus.lng !== null) {
          coords = [
            { lat: fromBus.lat, lng: fromBus.lng },
            { lat: toBus.lat, lng: toBus.lng }
          ];
        }
        
        if (coords && coords.length >= 2) {
          assets.push({
            id: tf.id,
            name: tf.name,
            class: 'transformer',
            subtype: 'transmission',
            coordinates: coords,
            heatmapValue: finiteMetric(tf.solved_loading_percent) ?? undefined,
          });
        }
      }
    });

    return assets;
  }

  private withVoltageMetadata(
    asset: InfrastructureAsset,
    nominalKv: number | null | undefined,
  ): InfrastructureAsset {
    const resolvedNominalKv = typeof nominalKv === 'number' && Number.isFinite(nominalKv) && nominalKv > 0
      ? nominalKv
      : undefined;
    const voltageScale = voltageThicknessScale(resolvedNominalKv, this.voltageThicknessDomain());
    return {
      ...asset,
      nominalKv: resolvedNominalKv,
      voltageScale,
      mapGeometryScale: this.toMapGeometryScale(voltageScale),
    };
  }

  private getLineNominalKv(fromBusId: string, toBusId: string, project: Project): number | null {
    const buses = project.data.buses;
    const fromBaseKv = buses.find(bus => bus.id === fromBusId)?.base_kv;
    if (typeof fromBaseKv === 'number' && Number.isFinite(fromBaseKv) && fromBaseKv > 0) {
      return fromBaseKv;
    }
    const toBaseKv = buses.find(bus => bus.id === toBusId)?.base_kv;
    return typeof toBaseKv === 'number' && Number.isFinite(toBaseKv) && toBaseKv > 0
      ? toBaseKv
      : null;
  }

  private assetVoltageScale(asset: InfrastructureAsset): number {
    return asset.voltageScale ?? NEUTRAL_VOLTAGE_THICKNESS_SCALE;
  }

  private assetMapGeometryScale(asset: InfrastructureAsset): number {
    return asset.mapGeometryScale ?? MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE;
  }

  private toMapGeometryScale(voltageScale: number): number {
    if (!Number.isFinite(voltageScale)) return MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE;
    if (voltageScale < NEUTRAL_VOLTAGE_THICKNESS_SCALE) {
      const interpolation = Math.max(0, Math.min(1,
        (voltageScale - MIN_VOLTAGE_THICKNESS_SCALE) /
        (NEUTRAL_VOLTAGE_THICKNESS_SCALE - MIN_VOLTAGE_THICKNESS_SCALE),
      ));
      return MAP_MIN_VOLTAGE_GEOMETRY_SCALE + interpolation *
        (MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE - MAP_MIN_VOLTAGE_GEOMETRY_SCALE);
    }
    const interpolation = Math.max(0, Math.min(1,
      (voltageScale - NEUTRAL_VOLTAGE_THICKNESS_SCALE) /
      (MAX_VOLTAGE_THICKNESS_SCALE - NEUTRAL_VOLTAGE_THICKNESS_SCALE),
    ));
    return MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE + interpolation *
      (MAP_MAX_VOLTAGE_GEOMETRY_SCALE - MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE);
  }

  private rebuildModel() {
    if (!this.rootGroup) return;

    this.clearRootGroup();
    this.hoverableMeshesMap.clear();
    this.pulseObjects = [];
    this.conductorPulses = [];
    this.warningLights = [];

    // Rebuild
    this.buildGeospatialGridModel();

    if (this.map) {
      const anchor = this.getAnchor();
      this.map.setCenter({ lat: anchor.lat, lng: anchor.lng });
      this.map.setZoom(anchor.zoom);
    } else {
      this.fitStandaloneCameraToModel();
    }
  }

  private clearRootGroup() {
    if (!this.rootGroup) return;

    this.rootGroup.traverse(child => {
      const renderable = child as THREE.Object3D & {
        geometry?: THREE.BufferGeometry;
        material?: THREE.Material | THREE.Material[];
      };
      renderable.geometry?.dispose();
      if (Array.isArray(renderable.material)) {
        renderable.material.forEach(material => {
          const mapped = material as THREE.Material & { map?: THREE.Texture | null };
          mapped.map?.dispose();
          material.dispose();
        });
      } else {
        const mapped = renderable.material as (THREE.Material & { map?: THREE.Texture | null }) | undefined;
        mapped?.map?.dispose();
        renderable.material?.dispose();
      }
    });
    this.rootGroup.clear();
  }

  /**
   * Translates geographic Lat/Lng coordinates into relative meter X & Z coordinates
   * from our local grid center anchor point.
   */
  private latLngToMeters(lat: number, lng: number): { x: number; z: number } {
    const anchor = this.getAnchor();
    const latOffset = lat - anchor.lat;
    const lngOffset = lng - anchor.lng;

    // 1 Degree Latitude = ~111,139 meters
    const z = -latOffset * 111139;
    // 1 Degree Longitude = ~111,139 * cos(lat) meters
    const x = lngOffset * 111139 * Math.cos(anchor.lat * Math.PI / 180);

    return { x, z };
  }

  /**
   * Procedurally builds complete highly detailed 3D grids inside rootGroup.
   */
  private buildGeospatialGridModel() {
    // Instantiate Content Group for coordinate layout adjustments
    this.contentGroup = new THREE.Group();
    if (this.isWebGLActive) {
      // Rotate 90 degrees around X-axis to map Three.js Y-Up coordinates to Google Maps Z-Up (ENU) coordinates
      this.contentGroup.rotation.x = Math.PI / 2;
    } else {
      this.contentGroup.rotation.x = 0;
    }
    this.rootGroup.add(this.contentGroup);

    const assets = this.getAssets();
    assets.filter(a => a.class !== 'power_line' && a.class !== 'cable').forEach((asset) => {
      const group = new THREE.Group();
      if (!asset.coordinates || asset.coordinates.length === 0) return;
      const pos = this.latLngToMeters(asset.coordinates[0].lat, asset.coordinates[0].lng);
      group.position.set(pos.x, 0, pos.z);
      group.name = asset.id;

      let primaryMesh: THREE.Object3D | null = null;

      if (asset.class === 'power_tower') {
        // High voltage lattice steel transmission tower
        primaryMesh = this.createTransmissionTower3D();
        group.add(primaryMesh);
      } else if (asset.class === 'utility_pole') {
        // Wooden utility pole
        primaryMesh = this.createUtilityPole3D();
        group.add(primaryMesh);
      } else if (asset.class === 'substation') {
        // Industrial transformer substation
        primaryMesh = this.createSubstation3D();
        primaryMesh.scale.setScalar(this.assetMapGeometryScale(asset));
        group.add(primaryMesh);
        const hitTarget = this.createSubstationHitTarget3D(asset);
        group.add(hitTarget);
        this.hoverableMeshesMap.set(hitTarget, asset);
      } else if (asset.class === 'transformer') {
        // Power transformer block
        primaryMesh = this.createTransformer3D();
        group.add(primaryMesh);
      } else if (asset.class === 'generator') {
        // Steam/Turbine industrial generator
        primaryMesh = this.createGenerator3D();
        group.add(primaryMesh);
      }

      if (primaryMesh) {
        group.userData['nominalKv'] = asset.nominalKv ?? null;
        group.userData['voltageScale'] = this.assetVoltageScale(asset);
        group.userData['mapGeometryScale'] = this.assetMapGeometryScale(asset);
        primaryMesh.userData['nominalKv'] = asset.nominalKv ?? null;
        primaryMesh.userData['voltageScale'] = this.assetVoltageScale(asset);
        primaryMesh.userData['mapGeometryScale'] = this.assetMapGeometryScale(asset);
        this.applyAssetHeatmapStyle(primaryMesh, asset);
        // Register primary mesh and its recursive children for hover checks
        if (asset.class !== 'substation') {
          primaryMesh.traverse((child) => {
            if (child instanceof THREE.Mesh) {
              this.hoverableMeshesMap.set(child, asset);
            }
          });
        }
        this.contentGroup.add(group);
      }
    });

    this.createBatchedMetricMarkers(assets);

    // Conductors and cables use a detailed renderer for small grids and two
    // fixed batched meshes for large imports: visible ribbons plus hit targets.
    const lineAssets = assets.filter(a => a.class === 'power_line' || a.class === 'cable');
    const lineSegmentCount = lineAssets.reduce(
      (count, line) => count + Math.max(0, line.coordinates.length - 1),
      0,
    );
    if (lineSegmentCount > DETAILED_LINE_SEGMENT_LIMIT) {
      this.createBatchedPowerLines3D(lineAssets);
    } else {
      lineAssets.forEach(line => this.createPowerLineConductor3D(line));
    }

    // Disable frustum culling on ALL child objects in rootGroup so Google Maps doesn't clip them
    this.rootGroup.traverse((child) => {
      child.frustumCulled = false;
    });
  }

  private assetMatchesHeatmap(asset: InfrastructureAsset): boolean {
    const mode = this.heatmapMode();
    return (mode === 'voltage' && asset.class === 'substation') ||
      (mode === 'line' && (asset.class === 'power_line' || asset.class === 'cable')) ||
      (mode === 'transformer' && asset.class === 'transformer');
  }

  private assetHeatmapColor(asset: InfrastructureAsset): string | null {
    const mode = this.heatmapMode();
    const value = finiteMetric(asset.heatmapValue);
    if (mode === 'off' || !this.assetMatchesHeatmap(asset) || value === null) return null;
    return heatmapColor(mode, value);
  }

  private applyAssetHeatmapStyle(object: THREE.Object3D, asset: InfrastructureAsset): void {
    const mode = this.heatmapMode();
    if (mode === 'off') return;
    const isTarget = this.assetMatchesHeatmap(asset);
    const metricColor = this.assetHeatmapColor(asset);
    const displayColor = metricColor ?? (isTarget ? '#334047' : '#202B30');
    const opacity = metricColor ? 1 : (isTarget ? 0.34 : 0.24);

    object.traverse(child => {
      const mesh = child as THREE.Mesh;
      if (!mesh.isMesh) return;
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const material of materials) {
        const styled = material as THREE.Material & {
          color?: THREE.Color;
          emissive?: THREE.Color;
          opacity: number;
          transparent: boolean;
          needsUpdate: boolean;
        };
        styled.color?.set(displayColor);
        if (styled.emissive && metricColor) {
          styled.emissive.set(displayColor).multiplyScalar(0.18);
        }
        styled.transparent = opacity < 1 || styled.transparent;
        styled.opacity = Math.min(styled.opacity, opacity);
        styled.needsUpdate = true;
      }
    });
  }

  private lineRenderColor(line: InfrastructureAsset): string {
    const mode = this.heatmapMode();
    if (mode === 'off') {
      const color = new THREE.Color('#39FF14');
      const mapScale = this.assetMapGeometryScale(line);
      if (mapScale < MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE) {
        const interpolation = Math.max(0, Math.min(1,
          (mapScale - MAP_MIN_VOLTAGE_GEOMETRY_SCALE) /
          (MAP_NEUTRAL_VOLTAGE_GEOMETRY_SCALE - MAP_MIN_VOLTAGE_GEOMETRY_SCALE),
        ));
        color.multiplyScalar(MAP_MIN_OFF_MODE_LUMINANCE +
          interpolation * (1 - MAP_MIN_OFF_MODE_LUMINANCE));
      }
      return `#${color.getHexString()}`;
    }
    if (mode !== 'line') return '#23363A';
    return this.assetHeatmapColor(line) ?? '#334047';
  }

  private createBatchedMetricMarkers(assets: InfrastructureAsset[]): void {
    const markerAssets = assets.filter(asset =>
      asset.coordinates.length > 0 && this.assetMatchesHeatmap(asset) && this.assetHeatmapColor(asset) !== null,
    );
    if (markerAssets.length === 0) return;

    const markerHeight = this.normalizedProject()?.id === 'WEST_COAST_GRID' ? 24 : 420;
    const positions: number[] = [];
    const colors: number[] = [];
    for (const asset of markerAssets) {
      const position = this.latLngToMeters(asset.coordinates[0].lat, asset.coordinates[0].lng);
      positions.push(position.x, markerHeight, position.z);
      const color = new THREE.Color(this.assetHeatmapColor(asset) ?? '#334047');
      colors.push(color.r, color.g, color.b);
    }

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    const markerTexture = this.createMetricMarkerTexture();

    const halo = new THREE.Points(
      geometry.clone(),
      new THREE.PointsMaterial({
        color: '#E8FCFF',
        map: markerTexture,
        size: 19,
        sizeAttenuation: false,
        transparent: true,
        opacity: 0.88,
        alphaTest: 0.08,
        depthTest: false,
        depthWrite: false,
      }),
    );
    halo.name = 'heatmap-metric-marker-halos';
    halo.renderOrder = 110;
    halo.userData['pointAssets'] = markerAssets;
    this.contentGroup.add(halo);

    const markers = new THREE.Points(
      geometry,
      new THREE.PointsMaterial({
        map: markerTexture,
        size: 12,
        sizeAttenuation: false,
        vertexColors: true,
        transparent: true,
        alphaTest: 0.08,
        depthTest: false,
        depthWrite: false,
      }),
    );
    markers.name = 'heatmap-metric-markers';
    markers.renderOrder = 111;
    markers.userData['pointAssets'] = markerAssets;
    markers.userData['heatmapMode'] = this.heatmapMode();
    this.contentGroup.add(markers);
  }

  private createMetricMarkerTexture(): THREE.CanvasTexture {
    const canvas = document.createElement('canvas');
    canvas.width = 64;
    canvas.height = 64;
    const context = canvas.getContext('2d');
    if (context) {
      context.clearRect(0, 0, 64, 64);
      context.fillStyle = '#FFFFFF';
      context.beginPath();
      context.arc(32, 32, 29, 0, Math.PI * 2);
      context.fill();
    }
    return new THREE.CanvasTexture(canvas);
  }

  // ================= PROGRAMMATIC 3D MODELS GENERATORS =================

  private createTransmissionTower3D(): THREE.Group {
    const tower = new THREE.Group();

    // Materials
    const steelMaterial = new THREE.MeshStandardMaterial({
      color: 0x8A95A5,
      roughness: 0.3,
      metalness: 0.8
    });
    const redLightMat = new THREE.MeshBasicMaterial({
      color: 0xFF0000,
      transparent: true,
      opacity: 1.0
    });
    const insulatorMat = new THREE.MeshStandardMaterial({
      color: 0x3A444C,
      roughness: 0.8
    });

    // 1. Slanted Main Leg Columns
    const legGeo = new THREE.CylinderGeometry(0.12, 0.25, 28);
    
    // Four outer legs
    const legOffsets = [
      { x: -3.5, z: -3.5, rx: 0.1, rz: -0.1 },
      { x: 3.5, z: -3.5, rx: 0.1, rz: 0.1 },
      { x: -3.5, z: 3.5, rx: -0.1, rz: -0.1 },
      { x: 3.5, z: 3.5, rx: -0.1, rz: 0.1 }
    ];

    legOffsets.forEach((offset) => {
      const leg = new THREE.Mesh(legGeo, steelMaterial);
      leg.position.set(offset.x * 0.5, 14, offset.z * 0.5);
      leg.rotation.x = offset.rx;
      leg.rotation.z = offset.rz;
      leg.castShadow = true;
      leg.receiveShadow = true;
      tower.add(leg);
    });

    // 2. Central bracing core trunk
    const coreGeo = new THREE.CylinderGeometry(1.2, 2.5, 28, 4);
    const coreMesh = new THREE.Mesh(coreGeo, new THREE.MeshStandardMaterial({
      color: 0x8A95A5,
      wireframe: true
    }));
    coreMesh.position.y = 14;
    tower.add(coreMesh);

    // 3. Horizontal crossarms at different heights
    // Lower crossarm at 20m
    const crossarmLower = new THREE.Mesh(new THREE.BoxGeometry(16, 0.4, 0.8), steelMaterial);
    crossarmLower.position.set(0, 20, 0);
    crossarmLower.castShadow = true;
    tower.add(crossarmLower);

    // Upper crossarm at 25m
    const crossarmUpper = new THREE.Mesh(new THREE.BoxGeometry(12, 0.4, 0.8), steelMaterial);
    crossarmUpper.position.set(0, 25, 0);
    crossarmUpper.castShadow = true;
    tower.add(crossarmUpper);

    // 4. Insulator bushings hanging from crossarms
    const insulatorGeo = new THREE.CylinderGeometry(0.2, 0.15, 2.5, 8);
    const insPositions = [
      { x: -7.5, y: 18.75 }, { x: 7.5, y: 18.75 }, // Lower crossarm outer ends
      { x: -5.5, y: 23.75 }, { x: 5.5, y: 23.75 }  // Upper crossarm outer ends
    ];

    insPositions.forEach((pos) => {
      const ins = new THREE.Mesh(insulatorGeo, insulatorMat);
      ins.position.set(pos.x, pos.y, 0);
      ins.castShadow = true;
      tower.add(ins);
    });

    // 5. Red Beacon Warning Light at peak (30m)
    const peakGeo = new THREE.CylinderGeometry(0.1, 0.8, 2, 4);
    const peak = new THREE.Mesh(peakGeo, steelMaterial);
    peak.position.set(0, 29, 0);
    tower.add(peak);

    const beaconGeo = new THREE.SphereGeometry(0.35, 16, 16);
    const beacon = new THREE.Mesh(beaconGeo, redLightMat);
    beacon.position.set(0, 30, 0);
    tower.add(beacon);
    this.warningLights.push(beacon);

    return tower;
  }

  private createUtilityPole3D(): THREE.Group {
    const pole = new THREE.Group();

    // Wood Material
    const woodMaterial = new THREE.MeshStandardMaterial({
      color: 0x4B382A,
      roughness: 0.9,
      metalness: 0.1
    });
    const metalMaterial = new THREE.MeshStandardMaterial({
      color: 0x707A80,
      roughness: 0.4
    });
    const glassMaterial = new THREE.MeshStandardMaterial({
      color: 0x33FFDD,
      roughness: 0.1,
      metalness: 0.9,
      transparent: true,
      opacity: 0.8
    });

    // 1. Tall brown wooden pole cylinder
    const trunkGeo = new THREE.CylinderGeometry(0.18, 0.28, 12, 8);
    const trunk = new THREE.Mesh(trunkGeo, woodMaterial);
    trunk.position.y = 6;
    trunk.castShadow = true;
    trunk.receiveShadow = true;
    pole.add(trunk);

    // 2. Horizontal wooden crossarm
    const armGeo = new THREE.BoxGeometry(3.5, 0.2, 0.2);
    const arm = new THREE.Mesh(armGeo, woodMaterial);
    arm.position.set(0, 11, 0);
    arm.castShadow = true;
    pole.add(arm);

    // Metal diagonal supports
    const supportL = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 1.8), metalMaterial);
    supportL.position.set(-0.6, 10.3, 0);
    supportL.rotation.z = -Math.PI / 4;
    pole.add(supportL);

    const supportR = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 1.8), metalMaterial);
    supportR.position.set(0.6, 10.3, 0);
    supportR.rotation.z = Math.PI / 4;
    pole.add(supportR);

    // 3. Glass Insulator bells on top of crossarm ends
    const insGeo = new THREE.CylinderGeometry(0.08, 0.12, 0.35, 8);
    const insL = new THREE.Mesh(insGeo, glassMaterial);
    insL.position.set(-1.6, 11.25, 0);
    pole.add(insL);

    const insR = new THREE.Mesh(insGeo, glassMaterial);
    insR.position.set(1.6, 11.25, 0);
    pole.add(insR);

    return pole;
  }

  private createSubstation3D(): THREE.Group {
    const substation = new THREE.Group();

    // Concrete pad
    const padMaterial = new THREE.MeshStandardMaterial({ color: 0x4E555C, roughness: 0.8 });
    const pad = new THREE.Mesh(new THREE.BoxGeometry(16, 0.4, 16), padMaterial);
    pad.position.y = 0.2;
    pad.receiveShadow = true;
    substation.add(pad);

    // Perimeter wirefence (faint grey box wireframe)
    const fenceGeo = new THREE.BoxGeometry(15.5, 2.5, 15.5);
    const fenceMat = new THREE.MeshBasicMaterial({ color: 0x506070, wireframe: true, transparent: true, opacity: 0.4 });
    const fence = new THREE.Mesh(fenceGeo, fenceMat);
    fence.position.y = 1.45;
    substation.add(fence);

    // Vertical metal terminal support frames
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x7E8B96, metalness: 0.8, roughness: 0.2 });
    
    // Main structural rack
    const r1 = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 7), frameMat); r1.position.set(-4, 3.5, -3); substation.add(r1);
    const r2 = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 7), frameMat); r2.position.set(4, 3.5, -3); substation.add(r2);
    const beam = new THREE.Mesh(new THREE.BoxGeometry(8.5, 0.25, 0.25), frameMat); beam.position.set(0, 7, -3); substation.add(beam);

    // Grid insulators on top of rack
    const insGeo = new THREE.CylinderGeometry(0.15, 0.1, 1.2, 8);
    const insMat = new THREE.MeshStandardMaterial({ color: 0xB33B19, roughness: 0.3 }); // Reddish brown glazed porcelain
    for (let i = -3; i <= 3; i += 3) {
      const ins = new THREE.Mesh(insGeo, insMat);
      ins.position.set(i, 7.6, -3);
      substation.add(ins);
    }

    // Steel control metal enclosures (rectangles)
    const boxGeo = new THREE.BoxGeometry(2.5, 3.2, 2.0);
    const boxMat = new THREE.MeshStandardMaterial({ color: 0x9AA5AE, metalness: 0.9, roughness: 0.3 });
    
    const controlUnit1 = new THREE.Mesh(boxGeo, boxMat);
    controlUnit1.position.set(-3.5, 1.8, 3.5);
    controlUnit1.castShadow = true;
    substation.add(controlUnit1);

    const controlUnit2 = new THREE.Mesh(boxGeo, boxMat);
    controlUnit2.position.set(3.5, 1.8, 3.5);
    controlUnit2.castShadow = true;
    substation.add(controlUnit2);

    return substation;
  }

  private createSubstationHitTarget3D(asset: InfrastructureAsset): THREE.Mesh {
    const geometry = new THREE.BoxGeometry(24, 12, 24);
    const material = new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0,
      depthWrite: false,
      colorWrite: false,
    });
    const hitTarget = new THREE.Mesh(geometry, material);
    hitTarget.name = `substation-hit-target-${asset.id}`;
    hitTarget.position.y = 6;
    hitTarget.userData['nominalKv'] = asset.nominalKv ?? null;
    hitTarget.userData['voltageScale'] = this.assetVoltageScale(asset);
    hitTarget.userData['mapGeometryScale'] = this.assetMapGeometryScale(asset);
    hitTarget.userData['renderLayer'] = 'hit';
    return hitTarget;
  }

  private createTransformer3D(): THREE.Group {
    const xfmr = new THREE.Group();

    const metalDark = new THREE.MeshStandardMaterial({ color: 0x2A323A, metalness: 0.9, roughness: 0.4 });
    const radiatorMat = new THREE.MeshStandardMaterial({ color: 0x3D4650, roughness: 0.6 });
    const bushingsMat = new THREE.MeshStandardMaterial({ color: 0x8D5C35, roughness: 0.4 });

    // 1. Concrete platform pad
    const pad = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.25, 5.5), radiatorMat);
    pad.position.y = 0.125;
    xfmr.add(pad);

    // 2. Heavy steel block transformer tank
    const tank = new THREE.Mesh(new THREE.BoxGeometry(3.5, 2.5, 3.0), metalDark);
    tank.position.y = 1.375;
    tank.castShadow = true;
    xfmr.add(tank);

    // 3. Side cooling radiator fins
    const finGeo = new THREE.BoxGeometry(0.12, 1.8, 2.6);
    for (let offset = -1.4; offset <= 1.4; offset += 0.7) {
      const finL = new THREE.Mesh(finGeo, radiatorMat);
      finL.position.set(-1.8, 1.3, offset);
      xfmr.add(finL);

      const finR = new THREE.Mesh(finGeo, radiatorMat);
      finR.position.set(1.8, 1.3, offset);
      xfmr.add(finR);
    }

    // 4. Glazed porcelain Bushings on top
    const bushGeo = new THREE.CylinderGeometry(0.08, 0.15, 1.1, 8);
    for (let xPos = -1.0; xPos <= 1.0; xPos += 1.0) {
      const bush = new THREE.Mesh(bushGeo, bushingsMat);
      bush.position.set(xPos, 3.0, 0);
      bush.rotation.x = -0.15;
      bush.castShadow = true;
      xfmr.add(bush);
    }

    return xfmr;
  }

  private createGenerator3D(): THREE.Group {
    const gen = new THREE.Group();

    const silverMat = new THREE.MeshStandardMaterial({ color: 0xB0BAC6, metalness: 0.9, roughness: 0.15 });
    const cyberBlue = new THREE.MeshStandardMaterial({ color: 0x1A2535, roughness: 0.5 });
    const glowingYellow = new THREE.MeshBasicMaterial({ color: 0xFFDD00 });

    // Concrete building base pad
    const base = new THREE.Mesh(new THREE.BoxGeometry(9, 0.5, 12), cyberBlue);
    base.position.y = 0.25;
    base.receiveShadow = true;
    gen.add(base);

    // Large main turbine cylinder block
    const turbine = new THREE.Mesh(new THREE.CylinderGeometry(2.4, 2.4, 8, 16), silverMat);
    turbine.position.set(0, 2.65, 0);
    turbine.rotation.x = Math.PI / 2;
    turbine.castShadow = true;
    gen.add(turbine);

    // Generator cooling ventilation stack
    const stack = new THREE.Mesh(new THREE.BoxGeometry(2.5, 4.5, 2.5), cyberBlue);
    stack.position.set(0, 2.5, -4);
    stack.castShadow = true;
    gen.add(stack);

    // Circular cooling fan opening on stack
    const fan = new THREE.Mesh(new THREE.CylinderGeometry(0.9, 0.9, 0.1, 16), silverMat);
    fan.position.set(0, 4.8, -4);
    gen.add(fan);

    // Glowing energy ring around main cylinder
    const ringGeo = new THREE.TorusGeometry(2.5, 0.12, 8, 32);
    const energyRing = new THREE.Mesh(ringGeo, glowingYellow);
    energyRing.position.set(0, 2.65, 1.5);
    energyRing.rotation.x = Math.PI / 2;
    gen.add(energyRing);
    this.pulseObjects.push(energyRing);

    return gen;
  }

  /**
   * Procedurally generates a beautiful 3D power line or cable suspended between nodes
   * with a natural, realistic parabolic catenary sag.
   */
  private createBatchedPowerLines3D(lines: InfrastructureAsset[]) {
    const positions: number[] = [];
    const colors: number[] = [];
    const hitPositions: number[] = [];
    const triangleAssets: InfrastructureAsset[] = [];
    const triangleAssetIndices: number[] = [];
    const drawMetadata: BatchedLineDrawMetadata[] = [];
    const isRegionalGrid = this.normalizedProject()?.id !== 'WEST_COAST_GRID';
    const metersPerPixel = this.mapMetersPerPixelAtAnchor();

    lines.forEach((line, assetIndex) => {
      const height = (line.class === 'power_line' ? 22 : 11) * (isRegionalGrid ? 8 : 1);
      const conductorCount = line.class === 'power_line' ? 3 : 1;
      const mapGeometryScale = this.assetMapGeometryScale(line);
      const hitConductorSpacing = (line.class === 'power_line'
        ? MAP_HIT_CONDUCTOR_SPACING_PX * metersPerPixel
        : 0);
      const conductorSpacing = (line.class === 'power_line'
        ? MAP_CONDUCTOR_SPACING_PX * metersPerPixel * mapGeometryScale
        : 0);
      const visualHalfWidth = (line.class === 'power_line'
        ? MAP_POWER_LINE_HALF_WIDTH_PX
        : MAP_CABLE_HALF_WIDTH_PX) * metersPerPixel * mapGeometryScale;
      const hitHalfWidth = MAP_HIT_HALF_WIDTH_PX * metersPerPixel;
      const renderColor = this.lineRenderColor(line);
      const color = new THREE.Color(renderColor);
      drawMetadata.push({
        id: line.id,
        nominalKv: line.nominalKv ?? null,
        voltageScale: this.assetVoltageScale(line),
        mapGeometryScale,
        visualHalfWidth,
        conductorSpacing,
        hitConductorSpacing,
        color: renderColor,
      });

      for (let index = 0; index < line.coordinates.length - 1; index++) {
        const start = this.latLngToMeters(line.coordinates[index].lat, line.coordinates[index].lng);
        const end = this.latLngToMeters(line.coordinates[index + 1].lat, line.coordinates[index + 1].lng);
        const p1 = new THREE.Vector3(start.x, height, start.z);
        const p2 = new THREE.Vector3(end.x, height, end.z);
        const direction = new THREE.Vector3().subVectors(p2, p1).normalize();
        const perpendicular = new THREE.Vector3(-direction.z, 0, direction.x).normalize();

        for (let conductor = 0; conductor < conductorCount; conductor++) {
          const offset = conductorCount === 3 ? (conductor - 1) * conductorSpacing : 0;
          const startPoint = p1.clone().addScaledVector(perpendicular, offset);
          const endPoint = p2.clone().addScaledVector(perpendicular, offset);
          const hitOffset = conductorCount === 3 ? (conductor - 1) * hitConductorSpacing : 0;
          const hitStartPoint = p1.clone().addScaledVector(perpendicular, hitOffset);
          const hitEndPoint = p2.clone().addScaledVector(perpendicular, hitOffset);
          this.appendBatchedLineQuad(
            positions,
            colors,
            startPoint,
            endPoint,
            perpendicular,
            visualHalfWidth,
            color,
          );
          this.appendBatchedLineQuad(
            hitPositions,
            null,
            hitStartPoint,
            hitEndPoint,
            perpendicular,
            hitHalfWidth,
            color,
          );
          triangleAssets.push(line, line);
          triangleAssetIndices.push(assetIndex, assetIndex);
        }
      }
    });

    if (positions.length === 0) return;

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    const material = new THREE.MeshBasicMaterial({
      vertexColors: true,
      transparent: true,
      opacity: this.heatmapMode() === 'off' ? 0.68 : 0.85,
      side: THREE.DoubleSide,
    });
    const conductorMesh = new THREE.Mesh(geometry, material);
    conductorMesh.name = 'batched-grid-conductors';
    conductorMesh.userData['triangleAssets'] = triangleAssets;
    conductorMesh.userData['triangleAssetIndices'] = triangleAssetIndices;
    conductorMesh.userData['drawMetadata'] = drawMetadata;
    conductorMesh.userData['heatmapMode'] = this.heatmapMode();
    conductorMesh.userData['nominalKvs'] = lines.map(line => line.nominalKv ?? null);
    conductorMesh.userData['voltageScales'] = lines.map(line => this.assetVoltageScale(line));
    conductorMesh.userData['mapGeometryScales'] = lines.map(line => this.assetMapGeometryScale(line));
    conductorMesh.frustumCulled = false;
    this.contentGroup.add(conductorMesh);

    const hitGeometry = new THREE.BufferGeometry();
    hitGeometry.setAttribute('position', new THREE.Float32BufferAttribute(hitPositions, 3));
    const hitMaterial = new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0,
      depthWrite: false,
      colorWrite: false,
      side: THREE.DoubleSide,
    });
    const hitMesh = new THREE.Mesh(hitGeometry, hitMaterial);
    hitMesh.name = 'batched-grid-conductor-hit-target';
    hitMesh.userData['triangleAssets'] = triangleAssets;
    hitMesh.userData['triangleAssetIndices'] = triangleAssetIndices;
    hitMesh.frustumCulled = false;
    this.contentGroup.add(hitMesh);
  }

  private appendBatchedLineQuad(
    positions: number[],
    colors: number[] | null,
    startPoint: THREE.Vector3,
    endPoint: THREE.Vector3,
    perpendicular: THREE.Vector3,
    halfWidth: number,
    color: THREE.Color,
  ): void {
    const startLeft = startPoint.clone().addScaledVector(perpendicular, halfWidth);
    const startRight = startPoint.clone().addScaledVector(perpendicular, -halfWidth);
    const endLeft = endPoint.clone().addScaledVector(perpendicular, halfWidth);
    const endRight = endPoint.clone().addScaledVector(perpendicular, -halfWidth);
    const vertices = [startLeft, endLeft, endRight, startLeft, endRight, startRight];
    for (const vertex of vertices) {
      positions.push(vertex.x, vertex.y, vertex.z);
      colors?.push(color.r, color.g, color.b);
    }
  }

  private createPowerLineConductor3D(line: InfrastructureAsset) {
    if (!line || !line.coordinates || line.coordinates.length < 2) return;

    // Determine if we are rendering a regional scale grid (like Hawaii/IEEE) vs a standard local grid
    const project = this.normalizedProject();
    const isRegionalGrid = project?.id !== 'WEST_COAST_GRID';
    const metersPerPixel = this.mapMetersPerPixelAtAnchor();

    // Heights (Altitudes) based on class (scale up for regional view so they clear ground and are visible)
    const startHeight = (line.class === 'power_line' ? 22 : 11) * (isRegionalGrid ? 8 : 1);
    const endHeight = (line.class === 'power_line' ? 22 : 11) * (isRegionalGrid ? 8 : 1);
    const sags = (line.class === 'power_line' ? 4 : 1.5) * (isRegionalGrid ? 12 : 1.5); // sagging amplitude

    // Create realistic curves (multiple phases for transmission towers!)
    const numConductors = line.class === 'power_line' ? 3 : 1; // 3-phase high voltage vs single distribution wire
    const voltageScale = this.assetVoltageScale(line);
    const mapGeometryScale = this.assetMapGeometryScale(line);
    const hitConductorSpacing = (line.class === 'power_line'
      ? MAP_HIT_CONDUCTOR_SPACING_PX * metersPerPixel
      : 0);
    const conductorSpacing = (line.class === 'power_line'
      ? MAP_CONDUCTOR_SPACING_PX * metersPerPixel * mapGeometryScale
      : 0);
    
    // Keep visible geometry in a narrow screen-space range at the fitted zoom.
    const isPowerLine = line.class === 'power_line';
    const coreRadius = (isPowerLine
      ? MAP_POWER_LINE_HALF_WIDTH_PX
      : MAP_CABLE_HALF_WIDTH_PX) * metersPerPixel * mapGeometryScale;
    const glowRadius = (isPowerLine
      ? MAP_POWER_LINE_GLOW_RADIUS_PX
      : MAP_CABLE_GLOW_RADIUS_PX) * metersPerPixel * mapGeometryScale;
    const hitRadius = MAP_HIT_HALF_WIDTH_PX * metersPerPixel;

    // Materials: Dark green core and vibrant neon-green glowing outer jacket
    const renderColor = this.lineRenderColor(line);
    const lineIsTarget = this.heatmapMode() === 'line' && this.assetHeatmapColor(line) !== null;
    const coreMat = new THREE.MeshBasicMaterial({
      color: renderColor,
      transparent: this.heatmapMode() !== 'off' && !lineIsTarget,
      opacity: this.heatmapMode() !== 'off' && !lineIsTarget ? 0.35 : 1,
      side: THREE.DoubleSide
    });

    const glowMat = new THREE.MeshBasicMaterial({
      color: renderColor,
      transparent: true,
      opacity: lineIsTarget ? 0.55 : (this.heatmapMode() === 'off' ? 0.35 : 0.12),
      depthWrite: false, // Prevents transparent sleeve from clipping other depth objects
      side: THREE.DoubleSide
    });
    const hitMat = new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0,
      depthWrite: false,
      colorWrite: false,
    });

    // Draw each segment of the line coordinates path
    for (let s = 0; s < line.coordinates.length - 1; s++) {
      const startPos = this.latLngToMeters(line.coordinates[s].lat, line.coordinates[s].lng);
      const endPos = this.latLngToMeters(line.coordinates[s+1].lat, line.coordinates[s+1].lng);

      const p1 = new THREE.Vector3(startPos.x, startHeight, startPos.z);
      const p2 = new THREE.Vector3(endPos.x, endHeight, endPos.z);

      for (let c = 0; c < numConductors; c++) {
        // Offset perpendicular to path
        const dir = new THREE.Vector3().subVectors(p2, p1).normalize();
        const perpendicular = new THREE.Vector3(-dir.z, 0, dir.x).normalize();

        let offsetAmt = 0;
        if (numConductors === 3) {
          offsetAmt = (c - 1) * conductorSpacing;
        }

        const cp1 = p1.clone().addScaledVector(perpendicular, offsetAmt);
        const cp2 = p2.clone().addScaledVector(perpendicular, offsetAmt);
        const hitOffsetAmt = numConductors === 3 ? (c - 1) * hitConductorSpacing : 0;
        const hitCp1 = p1.clone().addScaledVector(perpendicular, hitOffsetAmt);
        const hitCp2 = p2.clone().addScaledVector(perpendicular, hitOffsetAmt);

        // Midpoint coordinate with parabolic sag
        const midPoint = new THREE.Vector3()
          .addVectors(cp1, cp2)
          .multiplyScalar(0.5);
        midPoint.y -= sags; // lower the height in the middle to represent gravity curve sag

        // Build Quadratic Bezier curve
        const curve = new THREE.QuadraticBezierCurve3(cp1, midPoint, cp2);
        const hitMidPoint = new THREE.Vector3()
          .addVectors(hitCp1, hitCp2)
          .multiplyScalar(0.5);
        hitMidPoint.y -= sags;
        const hitCurve = new THREE.QuadraticBezierCurve3(hitCp1, hitMidPoint, hitCp2);

        // Render 3D solid core wire and glowing sleeve using highly robust segmented cylinders
        const segmentsCount = 12;
        const points = curve.getPoints(segmentsCount);
        const hitPoints = hitCurve.getPoints(segmentsCount);
        for (let i = 0; i < points.length - 1; i++) {
          const pA = points[i];
          const pB = points[i+1];
          const segmentDist = pA.distanceTo(pB);
          const segmentMid = new THREE.Vector3().addVectors(pA, pB).multiplyScalar(0.5);
          const segmentDir = new THREE.Vector3().subVectors(pB, pA).normalize();

          // Core cylinder segment
          const coreGeo = new THREE.CylinderGeometry(coreRadius, coreRadius, segmentDist, 5, 1);
          const coreMesh = new THREE.Mesh(coreGeo, coreMat);
          coreMesh.position.copy(segmentMid);
          coreMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), segmentDir);
          coreMesh.userData['nominalKv'] = line.nominalKv ?? null;
          coreMesh.userData['voltageScale'] = voltageScale;
          coreMesh.userData['mapGeometryScale'] = mapGeometryScale;
          coreMesh.userData['assetId'] = line.id;
          coreMesh.userData['conductorIndex'] = c;
          coreMesh.userData['segmentIndex'] = i;
          coreMesh.userData['renderLayer'] = 'core';
          this.hoverableMeshesMap.set(coreMesh, line);
          this.contentGroup.add(coreMesh);

          // Glow cylinder segment
          const glowGeo = new THREE.CylinderGeometry(glowRadius, glowRadius, segmentDist, 5, 1);
          const glowMesh = new THREE.Mesh(glowGeo, glowMat);
          glowMesh.position.copy(segmentMid);
          glowMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), segmentDir);
          glowMesh.userData['nominalKv'] = line.nominalKv ?? null;
          glowMesh.userData['voltageScale'] = voltageScale;
          glowMesh.userData['mapGeometryScale'] = mapGeometryScale;
          glowMesh.userData['assetId'] = line.id;
          glowMesh.userData['conductorIndex'] = c;
          glowMesh.userData['segmentIndex'] = i;
          glowMesh.userData['renderLayer'] = 'glow';
          this.hoverableMeshesMap.set(glowMesh, line);
          this.contentGroup.add(glowMesh);

          const hitPA = hitPoints[i];
          const hitPB = hitPoints[i + 1];
          const hitSegmentDist = hitPA.distanceTo(hitPB);
          const hitSegmentMid = new THREE.Vector3().addVectors(hitPA, hitPB).multiplyScalar(0.5);
          const hitSegmentDir = new THREE.Vector3().subVectors(hitPB, hitPA).normalize();
          const hitGeo = new THREE.CylinderGeometry(hitRadius, hitRadius, hitSegmentDist, 5, 1);
          const hitMesh = new THREE.Mesh(hitGeo, hitMat);
          hitMesh.position.copy(hitSegmentMid);
          hitMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), hitSegmentDir);
          hitMesh.userData['nominalKv'] = line.nominalKv ?? null;
          hitMesh.userData['voltageScale'] = voltageScale;
          hitMesh.userData['mapGeometryScale'] = mapGeometryScale;
          hitMesh.userData['assetId'] = line.id;
          hitMesh.userData['conductorIndex'] = c;
          hitMesh.userData['segmentIndex'] = i;
          hitMesh.userData['renderLayer'] = 'hit';
          this.hoverableMeshesMap.set(hitMesh, line);
          this.contentGroup.add(hitMesh);
        }

        // Add small animated electron pulse particle traveling along the conductor curve segment
        const pulseGeo = new THREE.SphereGeometry(
          (isPowerLine
            ? MAP_POWER_LINE_PULSE_RADIUS_PX
            : MAP_CABLE_PULSE_RADIUS_PX) * metersPerPixel * mapGeometryScale,
          8,
          8,
        );
        const pulseMat = new THREE.MeshBasicMaterial({
          color: 0xFFFF00, // Energized golden-yellow pulse to pop against the green glow
          transparent: true,
          opacity: 0.95
        });
        const pulse = new THREE.Mesh(pulseGeo, pulseMat);
        
        // Seed initial location
        const tSeed = Math.random();
        const pulsePt = curve.getPoint(tSeed);
        pulse.position.copy(pulsePt);

        this.contentGroup.add(pulse);

        this.conductorPulses.push({
          mesh: pulse,
          curve,
          progress: tSeed,
          speed: 0.003,
        });
      }
    }
  }

  // ================= EVENT LISTENER & INTERACTIVITY HANDLERS =================

  private setupMapRaycasting(mapElement: HTMLElement) {
    if (typeof window === 'undefined') return;

    // Attach mouse move for tooltip on maps overlay
    const handleMouseMove = (event: MouseEvent) => {
      const rect = mapElement.getBoundingClientRect();
      const clientX = event.clientX - rect.left;
      const clientY = event.clientY - rect.top;

      this.mouse.x = (clientX / rect.width) * 2 - 1;
      this.mouse.y = -(clientY / rect.height) * 2 + 1;

      this.performRaycastSearch();
    };

    mapElement.addEventListener('mousemove', handleMouseMove);
  }

  private setupMapCameraControls(mapElement: HTMLElement) {
    if (typeof window === 'undefined') return;

    let isRotating = false;
    let startX = 0;
    let startY = 0;
    let startHeading = 0;
    let startTilt = 0;

    // Prevent context menu
    mapElement.addEventListener('contextmenu', (e: MouseEvent) => {
      e.preventDefault();
    }, true);

    mapElement.addEventListener('pointerdown', (e: PointerEvent) => {
      if (e.button === 2) { // Right click
        isRotating = true;
        startX = e.clientX;
        startY = e.clientY;
        if (this.map) {
          startHeading = this.map.getHeading() || 0;
          startTilt = this.map.getTilt() || 0;
        }
        try {
          mapElement.setPointerCapture(e.pointerId);
        } catch {
          // Ignore pointer capture errors in non-supported environments
        }
        e.stopPropagation();
      }
    }, true);

    mapElement.addEventListener('pointermove', (e: PointerEvent) => {
      if (isRotating) {
        e.stopPropagation();
        const dx = e.clientX - startX;
        const dy = e.clientY - startY;

        if (this.map) {
          const headingSensitivity = 0.25;
          const tiltSensitivity = 0.15;
          const nextHeading = (startHeading + dx * headingSensitivity) % 360;
          const nextTilt = Math.min(85, Math.max(0, startTilt - dy * tiltSensitivity));
          this.map.setHeading(nextHeading);
          this.map.setTilt(nextTilt);
        }
      }
    }, true);

    const handlePointerUp = (e: PointerEvent) => {
      if (isRotating) {
        e.stopPropagation();
        isRotating = false;
        try {
          mapElement.releasePointerCapture(e.pointerId);
        } catch {
          // Ignore pointer release errors in non-supported environments
        }
      }
    };

    mapElement.addEventListener('pointerup', handlePointerUp, true);
    mapElement.addEventListener('pointercancel', handlePointerUp, true);
  }

  private onMouseMove = (event: MouseEvent) => {
    const container = this.canvasHolder.nativeElement;
    const rect = container.getBoundingClientRect();
    const clientX = event.clientX - rect.left;
    const clientY = event.clientY - rect.top;

    this.mouse.x = (clientX / rect.width) * 2 - 1;
    this.mouse.y = -(clientY / rect.height) * 2 + 1;

    this.performRaycastSearch();
  };

  private performRaycastSearch() {
    if (!this.camera) return;

    this.raycaster.setFromCamera(this.mouse, this.camera);
    
    // Scan rootGroup child objects
    const intersects = this.raycaster.intersectObjects(this.rootGroup.children, true);

    if (intersects.length > 0) {
      // Match hit mesh with its registered asset metadata
      let match: InfrastructureAsset | undefined;
      for (const intersect of intersects) {
        const obj = intersect.object;
        match = this.hoverableMeshesMap.get(obj);
        if (!match) {
          const triangleAssets = obj.userData?.['triangleAssets'] as InfrastructureAsset[] | undefined;
          const faceIndex = intersect.faceIndex;
          if (triangleAssets && typeof faceIndex === 'number') {
            match = triangleAssets[faceIndex];
          }
          const segmentAssets = obj.userData?.['segmentAssets'] as InfrastructureAsset[] | undefined;
          const segmentIndex = intersect.index;
          if (!match && segmentAssets && typeof segmentIndex === 'number') {
            match = segmentAssets[Math.floor(segmentIndex / 2)];
          }
          const pointAssets = obj.userData?.['pointAssets'] as InfrastructureAsset[] | undefined;
          if (!match && pointAssets && typeof segmentIndex === 'number') {
            match = pointAssets[segmentIndex];
          }
        }
        if (match) break;
      }

      if (match) {
        this.hoveredAssetName.set(match.name);
        this.hoveredAssetClass.set(match.class.replace('_', ' ').toUpperCase());
        this.hoveredAssetSubtype.set(match.subtype.toUpperCase());
        this.hoveredAssetId.set(match.id);
        return;
      }
    }

    // Clear hover stats if nothing intersected
    this.hoveredAssetName.set(null);
    this.hoveredAssetClass.set(null);
    this.hoveredAssetSubtype.set(null);
    this.hoveredAssetId.set(null);
  }

  private onWindowResize = () => {
    const container = this.canvasHolder.nativeElement;
    if (!container) return;
    this.debouncedOnContainerResize(container.clientWidth, container.clientHeight);
  };

  private setupResizeObserver() {
    if (typeof window === 'undefined' || !('ResizeObserver' in window)) return;

    const container = this.canvasHolder.nativeElement;
    this.resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        this.debouncedOnContainerResize(entry.contentRect.width, entry.contentRect.height);
      }
    });
    this.resizeObserver.observe(container);
  }

  private debouncedOnContainerResize(width: number, height: number) {
    if (this.resizeTimeoutId) {
      clearTimeout(this.resizeTimeoutId);
    }
    this.resizeTimeoutId = setTimeout(() => {
      this.onContainerResize(width, height);
    }, 200);
  }

  private onContainerResize(width: number, height: number) {
    if (!width || !height) return;

    // 1. Update fallback standalone ThreeJS scene
    if (!this.map && this.renderer && this.camera) {
      this.camera.aspect = width / height;
      this.camera.updateProjectionMatrix();
      this.renderer.setSize(width, height);
    }

    // 2. Trigger Google Maps API resize checks
    if (this.map) {
      const customWindow = window as unknown as {
        google?: {
          maps?: {
            event?: {
              trigger: (instance: unknown, eventName: string) => void;
            };
          };
        };
      };
      if (customWindow.google?.maps?.event?.trigger) {
        customWindow.google.maps.event.trigger(this.map, 'resize');
      }
      if (this.webglOverlay) {
        this.webglOverlay.requestRedraw();
      }
    }
  }

  private removeEventListeners() {
    if (typeof window !== 'undefined') {
      window.removeEventListener('resize', this.onWindowResize);
    }
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
  }

  /**
   * Helper function to navigate the map view to specific sub-systems
   */
  flyTo(assetId: string) {
    if (!this.map) {
      // In Standalone Orbit mode, rotate controls focus to target coordinates!
      const anchor = this.getAnchor();
      let targetLat = anchor.lat;
      let targetLng = anchor.lng;
      if (assetId === 'substation_west') {
        targetLat = 33.7932;
        targetLng = -117.8677;
      } else if (assetId === 'substation_east') {
        targetLat = 33.8010;
        targetLng = -117.8360;
      }
      
      const pos = this.latLngToMeters(targetLat, targetLng);
      
      // Animate camera target smoothly
      if (this.controls) {
        const target = new THREE.Vector3(pos.x, 0, pos.z);
        
        // Simple linear interpolation animation for controls center
        const duration = 60;
        let elapsed = 0;
        const startTarget = this.controls.target.clone();
        
        const animateCamTarget = () => {
          elapsed++;
          const t = elapsed / duration;
          // Smooth step easing
          const ease = t * t * (3 - 2 * t);
          this.controls!.target.lerpVectors(startTarget, target, ease);
          if (elapsed < duration) {
            requestAnimationFrame(animateCamTarget);
          }
        };
        animateCamTarget();
      }
      return;
    }

    // Google Maps PanTo
    const targetMap = {
      substation_west: { lat: 33.7932, lng: -117.8677 },
      substation_east: { lat: 33.8010, lng: -117.8360 }
    };

    const targetCoords = targetMap[assetId as 'substation_west' | 'substation_east'];
    if (targetCoords) {
      this.map.panTo(targetCoords);
      this.map.setZoom(17);
      this.map.setTilt(60);
    }
  }

  // ================= UTILITY INTERACTION METHODS =================

  private onFullscreenChange = () => {
    this.isFullscreen.set(!!document.fullscreenElement);
  };

  toggleFullscreen() {
    const container = document.getElementById('spatial-root-element');
    if (!container) return;

    if (!document.fullscreenElement) {
      container.requestFullscreen().then(() => {
        this.isFullscreen.set(true);
      }).catch(err => {
        console.error('Error enabling fullscreen:', err);
      });
    } else {
      document.exitFullscreen().then(() => {
        this.isFullscreen.set(false);
      }).catch(err => {
        console.error('Error exiting fullscreen:', err);
      });
    }
  }

  resetHeading() {
    if (this.map) {
      this.map.setHeading(0);
      this.mapHeading.set(0);
    } else if (this.controls && this.camera) {
      // Standalone mode: we want the camera to be at X=0, Z=distance relative to target
      const target = this.controls.target.clone();
      const currentDistance = this.camera.position.distanceTo(target);
      const dy = this.camera.position.y - target.y;
      const horizontalDist = Math.sqrt(Math.max(0.1, currentDistance * currentDistance - dy * dy));
      
      this.camera.position.set(
        target.x,
        target.y + dy,
        target.z + horizontalDist
      );
      this.controls.update();
    }
  }

  toggleStreetView() {
    if (!this.map) return;
    if (typeof this.map.getStreetView === 'function') {
      const panorama = this.map.getStreetView();
      if (panorama) {
        const isVisible = panorama.getVisible();
        panorama.setVisible(!isVisible);
        this.isStreetViewActive.set(!isVisible);
      }
    }
  }
}
