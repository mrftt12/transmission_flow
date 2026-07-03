import { Component, ElementRef, OnInit, OnDestroy, ViewChild, ChangeDetectionStrategy, signal, inject, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { MatIconModule } from '@angular/material/icon';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { ProjectService } from '../../services/project.service';

interface InfrastructureAsset {
  id: string;
  name: string;
  class: string;
  subtype: string;
  coordinates: { lat: number; lng: number }[];
}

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

      <!-- HUD and Collapsible Legend at bottom left -->
      <div class="absolute bottom-6 left-6 flex flex-col gap-3 z-10 w-[320px] font-sans">
        
        <!-- Collapsible Map Legend -->
        <div class="bg-[#12161B]/95 backdrop-blur-md rounded-xl border border-[#4f98a3]/20 shadow-2xl overflow-hidden flex flex-col transition-all duration-300">
          <!-- Header (Click to toggle) -->
          <button 
            (click)="legendExpanded.set(!legendExpanded())"
            class="w-full p-3 flex items-center justify-between border-b border-[#4f98a3]/10 hover:bg-gray-950/40 transition-colors text-left select-none cursor-pointer"
          >
            <div class="flex items-center gap-2">
              <mat-icon class="text-sm text-[#4f98a3]">map</mat-icon>
              <span class="text-xs font-bold text-white uppercase tracking-wider">Map Symbology Legend</span>
            </div>
            <mat-icon class="text-xs text-gray-400 transform transition-transform duration-200" [class.rotate-180]="legendExpanded()">
              expand_more
            </mat-icon>
          </button>

          <!-- Content -->
          @if (legendExpanded()) {
            <div class="p-3 text-[10px] text-gray-300 space-y-3.5 max-h-[300px] overflow-y-auto">
              
              <!-- Substations & Nodes -->
              <div class="space-y-1.5">
                <div class="text-[8px] uppercase font-mono tracking-wider text-gray-400 font-bold border-b border-gray-800 pb-0.5">Stations & Nodes</div>
                
                <div class="flex items-start gap-2.5">
                  <div class="w-4 h-4 bg-[#4E555C] border border-gray-500 rounded flex-shrink-0 flex items-center justify-center">
                    <mat-icon class="text-[9px] text-white">apartment</mat-icon>
                  </div>
                  <div>
                    <div class="font-bold text-white">Substations (115 kV Nodes)</div>
                    <div class="text-[9px] text-gray-400">Industrial concrete pad with terminal racks, reddish bushings, and control enclosures.</div>
                  </div>
                </div>

                <div class="flex items-start gap-2.5">
                  <div class="w-4 h-4 bg-[#B0BAC6] rounded flex-shrink-0 flex items-center justify-center relative overflow-hidden">
                    <div class="absolute inset-0 border border-yellow-400 rounded-full animate-pulse opacity-80"></div>
                    <mat-icon class="text-[9px] text-yellow-400">offline_bolt</mat-icon>
                  </div>
                  <div>
                    <div class="font-bold text-white">Generation Sources</div>
                    <div class="text-[9px] text-gray-400">Heavy turbine systems surrounded by an active glowing electromagnetic energy ring.</div>
                  </div>
                </div>
              </div>

              <!-- Transmission vs Distribution -->
              <div class="space-y-1.5">
                <div class="text-[8px] uppercase font-mono tracking-wider text-gray-400 font-bold border-b border-gray-800 pb-0.5">Lines & Supports</div>
                
                <div class="flex items-start gap-2.5">
                  <!-- Tower visual symbol -->
                  <div class="w-4 h-4 bg-[#4f98a3]/20 border border-[#4f98a3]/40 rounded flex-shrink-0 flex flex-col items-center justify-center relative">
                    <div class="w-1.5 h-1.5 bg-red-500 rounded-full animate-ping absolute top-0.5"></div>
                    <mat-icon class="text-[9px] text-[#4f98a3]">power</mat-icon>
                  </div>
                  <div>
                    <div class="font-bold text-white flex items-center gap-1.5">
                      <span>Transmission (115 kV)</span>
                      <span class="px-1 py-0.5 bg-green-500/10 text-[#39FF14] text-[7px] font-mono rounded">3-Phase</span>
                    </div>
                    <div class="text-[9px] text-gray-400">Conductors suspended at 22m with catenary sag and animated charge flow. Supported by 28m steel lattice towers with red flashing warning strobes.</div>
                  </div>
                </div>

                <div class="flex items-start gap-2.5">
                  <!-- Pole visual symbol -->
                  <div class="w-4 h-4 bg-amber-900/20 border border-amber-800/40 rounded flex-shrink-0 flex items-center justify-center">
                    <mat-icon class="text-[10px] text-amber-600">vertical_align_center</mat-icon>
                  </div>
                  <div>
                    <div class="font-bold text-white flex items-center gap-1.5">
                      <span>Distribution (12 kV)</span>
                      <span class="px-1 py-0.5 bg-blue-500/10 text-blue-400 text-[7px] font-mono rounded">1-Phase</span>
                    </div>
                    <div class="text-[9px] text-gray-400">Single conductor wire suspended at 11m, carrying lower local voltage. Supported by 12m wooden utility poles with glass insulators.</div>
                  </div>
                </div>
              </div>

              <!-- Grid Telemetry & Color State -->
              <div class="space-y-1.5">
                <div class="text-[8px] uppercase font-mono tracking-wider text-gray-400 font-bold border-b border-gray-800 pb-0.5">Grid Status Indicators</div>
                <div class="grid grid-cols-2 gap-2 text-[9px] pt-0.5">
                  <div class="flex items-center gap-1.5">
                    <span class="w-2 h-2 rounded-full bg-[#39FF14] shadow-[0_0_6px_#39FF14]"></span>
                    <span class="text-white">Conductor Glow</span>
                  </div>
                  <div class="flex items-center gap-1.5">
                    <span class="w-2 h-2 rounded-full bg-[#FFFF00] shadow-[0_0_6px_#FFFF00]"></span>
                    <span class="text-white">Active Power Flow</span>
                  </div>
                </div>
              </div>

            </div>
          }
        </div>

        <!-- Telemetry HUD -->
        <div class="p-4 bg-[#12161B]/95 backdrop-blur-md rounded-xl border border-[#4f98a3]/20 shadow-2xl w-full">
          <div class="text-[8px] uppercase tracking-widest font-mono text-gray-400 mb-1">Spatial Asset Telemetry</div>
          @if (hoveredAssetName()) {
            <div class="text-xs font-bold text-[#4f98a3] uppercase">{{ hoveredAssetName() }}</div>
            <div class="text-[10px] text-gray-300 mt-1 flex flex-col gap-0.5">
              <div>Type: <span class="font-mono text-white text-[9px]">{{ hoveredAssetClass() }}</span></div>
              <div>Subtype: <span class="font-mono text-white text-[9px]">{{ hoveredAssetSubtype() }}</span></div>
              <div>ID: <span class="font-mono text-white text-[9px]">{{ hoveredAssetId() }}</span></div>
            </div>
          } @else {
            <div class="text-xs text-gray-500 italic">Hover 3D elements to inspect geospatial assets...</div>
          }
        </div>

      </div>

      <!-- Toggle Street View Button in top left -->
      <div class="absolute top-6 left-6 flex flex-col gap-3 z-10">
        <button 
          (click)="toggleStreetView()"
          [class.border-[#39FF14]]="isStreetViewActive()"
          [class.text-[#39FF14]]="isStreetViewActive()"
          [class.shadow-[0_0_12px_rgba(57,255,20,0.35)]]="isStreetViewActive()"
          [disabled]="!mapInitialized()"
          class="w-11 h-11 rounded-full bg-[#12161B]/95 hover:bg-[#12161B] border border-[#4f98a3]/20 hover:border-[#4f98a3]/50 shadow-2xl flex items-center justify-center transition-all text-gray-300 hover:text-white disabled:opacity-40 disabled:cursor-not-allowed group cursor-pointer"
          [title]="!mapInitialized() ? 'Street View requires Map mode with API key' : (isStreetViewActive() ? 'Exit Street View' : 'Toggle Street View')"
        >
          <mat-icon class="text-xl group-hover:scale-110 transition-transform">streetview</mat-icon>
        </button>
      </div>

      <!-- Compass and Fullscreen control in bottom right -->
      <div class="absolute bottom-6 right-6 flex flex-col items-center gap-3 z-10">
        <!-- Compass Needle Button -->
        <button 
          (click)="resetHeading()"
          class="w-12 h-12 rounded-full bg-[#12161B]/95 hover:bg-[#12161B] border border-[#4f98a3]/20 hover:border-[#4f98a3]/50 shadow-2xl flex items-center justify-center transition-all group cursor-pointer"
          title="Reset Map Orientation (Face North)"
        >
          <div class="relative w-10 h-10 flex items-center justify-center pointer-events-none">
            <!-- Static Compass Ring / Markings -->
            <svg class="absolute inset-0 w-full h-full text-gray-500 text-[8px] font-bold font-mono select-none pointer-events-none" viewBox="0 0 100 100">
              <text x="50" y="16" text-anchor="middle" fill="#E2E8F0" class="font-bold">N</text>
              <text x="50" y="94" text-anchor="middle" fill="#475569">S</text>
              <text x="89" y="55" text-anchor="middle" fill="#475569">E</text>
              <text x="13" y="55" text-anchor="middle" fill="#475569">W</text>
            </svg>
            <!-- Rotating Needle -->
            <div 
              class="w-8 h-8 flex items-center justify-center transition-transform duration-200 pointer-events-none"
              [style.transform]="'rotate(' + mapHeading() + 'deg)'"
            >
              <svg viewBox="0 0 100 100" class="w-6 h-6">
                <!-- North Needle (Red) -->
                <polygon points="50,10 62,50 50,42" fill="#EF4444" />
                <polygon points="50,10 38,50 50,42" fill="#F87171" />
                <!-- South Needle (Silver) -->
                <polygon points="50,90 62,50 50,42" fill="#94A3B8" />
                <polygon points="50,90 38,50 50,42" fill="#CBD5E1" />
                <!-- Center Pin -->
                <circle cx="50" cy="42" r="4" fill="#0F172A" />
              </svg>
            </div>
          </div>
        </button>

        <!-- Fullscreen Button -->
        <button 
          (click)="toggleFullscreen()"
          class="w-11 h-11 rounded-full bg-[#12161B]/95 hover:bg-[#12161B] border border-[#4f98a3]/20 hover:border-[#4f98a3]/50 shadow-2xl flex items-center justify-center transition-all text-gray-300 hover:text-white group cursor-pointer"
          [title]="isFullscreen() ? 'Exit Full Screen' : 'Expand to Full Screen'"
        >
          <mat-icon class="text-xl group-hover:scale-115 transition-transform">{{ isFullscreen() ? 'fullscreen_exit' : 'fullscreen' }}</mat-icon>
        </button>
      </div>

      <!-- Control hints overlay at top right -->
      <div class="absolute top-20 right-6 p-3 bg-[#12161B]/80 backdrop-blur-md rounded-lg border border-gray-800 text-[9px] font-mono text-gray-400 z-10 select-none flex flex-col gap-1.5">
        <div class="font-bold text-gray-300 uppercase text-[8px] tracking-wider mb-0.5">Navigation</div>
        <div class="flex items-center gap-1.5"><span class="text-white font-bold">Left Click + Drag</span> Pan Scene</div>
        <div class="flex items-center gap-1.5"><span class="text-white font-bold">Right Click + Drag</span> Rotate Camera</div>
        <div class="flex items-center gap-1.5"><span class="text-white font-bold">Scroll Wheel</span> Zoom In/Out</div>
      </div>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class SpatialViewComponent implements OnInit, OnDestroy {
  @ViewChild('canvasHolder', { static: true }) canvasHolder!: ElementRef<HTMLDivElement>;

  projectService = inject(ProjectService);

  constructor() {
    effect(() => {
      const activeProj = this.projectService.activeProject();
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

  // Animation assets
  private pulseObjects: THREE.Mesh[] = [];
  private warningLights: THREE.Mesh[] = [];
  private hoverableMeshesMap = new Map<THREE.Object3D, InfrastructureAsset>();
  private isWebGLActive = false;

  ngOnInit() {
    // Delay initialization slightly to ensure container is fully dimensioned
    setTimeout(() => {
      this.initView();
    }, 150);

    if (typeof document !== 'undefined') {
      document.addEventListener('fullscreenchange', this.onFullscreenChange);
    }
  }

  ngOnDestroy() {
    if (this.animationFrameId) {
      cancelAnimationFrame(this.animationFrameId);
    }
    if (this.renderer) {
      this.renderer.dispose();
    }
    if (this.controls) {
      this.controls.dispose();
    }
    if (this.resizeTimeoutId) {
      clearTimeout(this.resizeTimeoutId);
    }
    if (typeof document !== 'undefined') {
      document.removeEventListener('fullscreenchange', this.onFullscreenChange);
    }
    this.removeEventListeners();
  }

  private async initView() {
    let key = this.getGoogleMapsKey();

    // If no valid key is present locally, attempt to fetch from secure backend config
    if (!key || key === 'YOUR_API_KEY' || key.length <= 10) {
      try {
        const response = await fetch('/api/v1/config');
        if (response.ok) {
          const config = await response.json();
          if (config && config.GOOGLE_MAPS_PLATFORM_KEY) {
            key = config.GOOGLE_MAPS_PLATFORM_KEY;
            const customWindow = window as unknown as Record<string, string>;
            customWindow['GOOGLE_MAPS_PLATFORM_KEY'] = key;
          }
        }
      } catch (err) {
        console.error('Failed to load secure map configuration:', err);
      }
    }

    const hasValidKey = Boolean(key) && key !== 'YOUR_API_KEY' && key.length > 10;

    if (hasValidKey) {
      this.loadGoogleMapsAndRender();
    } else {
      this.renderInteractiveThreeJSStandalone();
    }

    this.setupResizeObserver();
  }

  private getGoogleMapsKey(): string {
    const customWindow = window as unknown as Record<string, string | Record<string, Record<string, string>>>;
    const processKey = typeof process !== 'undefined' ? (process.env as Record<string, string | undefined>)?.[ 'GOOGLE_MAPS_PLATFORM_KEY' ] : '';
    return processKey || (customWindow['GOOGLE_MAPS_PLATFORM_KEY'] as string) || '';
  }

  /**
   * Loads the Google Maps JS SDK dynamically and embeds inside WebGLOverlayView
   */
  private loadGoogleMapsAndRender() {
    const key = this.getGoogleMapsKey();
    if (typeof window === 'undefined') return;

    const customWindow = window as unknown as { google?: { maps?: Record<string, unknown> } };
    if (customWindow.google?.maps?.['importLibrary']) {
      this.initializeGoogleMap();
      return;
    }

    // Google Maps JS API Dynamic Bootstrap Loader (IIFE Pattern)
    // Ref: https://developers.google.com/maps/documentation/javascript/load-maps-js-api#dynamic-library-import
    customWindow.google = customWindow.google || {};
    customWindow.google.maps = customWindow.google.maps || {};
    const d = customWindow.google.maps;
    const q = "__ib__";
    const l = "importLibrary";

    if (!d[l]) {
      const r = (f: string, e: unknown) => {
        d[q] = d[q] || [];
        (d[q] as unknown[][]).push([f, e]);
        return Promise.reject(Error("The Google Maps JavaScript API not initialized."));
      };

      const s = (f: string) => {
        return Promise.resolve().then(() => {
          const e = Error("The Google Maps JavaScript API loading: " + f) as Error & { code?: string };
          e.code = "ERR_LOADING_3D";
          return Promise.reject(e);
        });
      };

      d[l] = (f: string, e: unknown) => r(f, e);

      const script = document.createElement('script');
      script.src = `https://maps.googleapis.com/maps/api/js?key=${key}&v=weekly&libraries=geometry&map_ids=1b10a91fa2c97df36bad631b,DEMO_MAP_ID,6ff521ff117830d6`;
      script.async = true;
      script.defer = true;
      script.onload = () => {
        this.initializeGoogleMap();
      };
      script.onerror = () => {
        d[l] = s;
        this.renderInteractiveThreeJSStandalone();
      };
      document.head.appendChild(script);
    } else {
      this.initializeGoogleMap();
    }
  }

  private async initializeGoogleMap() {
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
      this.renderInteractiveThreeJSStandalone();
    }
  }



  /**
   * Generates a completely interactive, standalone 3D Grid Workspace
   * using a beautiful futuristic space/cyber grid when Google Maps Key is missing.
   */
  private renderInteractiveThreeJSStandalone() {
    const container = this.canvasHolder.nativeElement;
    container.innerHTML = '';

    // Create standard scene
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color('#0A0C0E');
    this.scene.fog = new THREE.FogExp2('#0A0C0E', 0.0015);

    // Setup camera
    const aspect = container.clientWidth / container.clientHeight;
    this.camera = new THREE.PerspectiveCamera(45, aspect, 1, 3000);
    this.camera.position.set(0, 180, 280);

    // Setup renderer
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setSize(container.clientWidth, container.clientHeight);
    this.renderer.setPixelRatio(window.devicePixelRatio);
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

    // Event listeners
    window.addEventListener('resize', this.onWindowResize);
    this.renderer.domElement.addEventListener('mousemove', this.onMouseMove);

    // Render loop
    const animate = () => {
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

  private getAnchor() {
    const project = this.projectService.activeProject();
    if (project && project.id === 'HAWAII_GRID') {
      return { lat: 21.43, lng: -157.92, zoom: 11 };
    }
    return { lat: ANCHOR_LAT, lng: ANCHOR_LNG, zoom: 15.5 };
  }

  private getAssets(): InfrastructureAsset[] {
    const project = this.projectService.activeProject();
    if (!project || project.id !== 'HAWAII_GRID') return ORANGE_ASSETS;

    const assets: InfrastructureAsset[] = [];

    // 1. Group buses by substation or create substation for unique names
    const substationsMap = new Map<string, { lat: number; lng: number }>();
    project.data.buses.forEach(bus => {
      if (bus.lat !== undefined && bus.lng !== undefined) {
        const name = bus.substation_name || bus.name;
        substationsMap.set(name, { lat: bus.lat, lng: bus.lng });
      }
    });

    substationsMap.forEach((coords, name) => {
      assets.push({
        id: `SUB_${name.replace(/\s+/g, '_')}`,
        name: `${name} Substation`,
        class: 'substation',
        subtype: 'transmission',
        coordinates: [{ lat: coords.lat, lng: coords.lng }]
      });
    });

    // 2. Add Generators
    project.data.generators.forEach(gen => {
      const bus = project.data.buses.find(b => b.id === gen.bus_id);
      if (bus && bus.lat !== undefined && bus.lng !== undefined) {
        assets.push({
          id: gen.id,
          name: gen.name,
          class: 'generator',
          subtype: 'power',
          coordinates: [{ lat: bus.lat, lng: bus.lng }]
        });
      }
    });

    // 3. Add Lines as power lines/conductors!
    project.data.lines.forEach(line => {
      const fromBus = project.data.buses.find(b => b.id === line.from_bus);
      const toBus = project.data.buses.find(b => b.id === line.to_bus);
      if (fromBus && toBus && fromBus.lat !== undefined && fromBus.lng !== undefined && toBus.lat !== undefined && toBus.lng !== undefined) {
        assets.push({
          id: line.id,
          name: line.name,
          class: 'power_line',
          subtype: 'power',
          coordinates: [
            { lat: fromBus.lat, lng: fromBus.lng },
            { lat: toBus.lat, lng: toBus.lng }
          ]
        });
      }
    });

    // 4. Add Transformers
    project.data.transformers.forEach(tf => {
      const fromBus = project.data.buses.find(b => b.id === tf.from_bus);
      const toBus = project.data.buses.find(b => b.id === tf.to_bus);
      if (fromBus && toBus && fromBus.lat !== undefined && fromBus.lng !== undefined && toBus.lat !== undefined && toBus.lng !== undefined) {
        assets.push({
          id: tf.id,
          name: tf.name,
          class: 'cable',
          subtype: 'power',
          coordinates: [
            { lat: fromBus.lat, lng: fromBus.lng },
            { lat: toBus.lat, lng: toBus.lng }
          ]
        });
      }
    });

    return assets;
  }

  private rebuildModel() {
    if (!this.rootGroup) return;

    // Clear old meshes
    while (this.rootGroup.children.length > 0) {
      this.rootGroup.remove(this.rootGroup.children[0]);
    }
    this.hoverableMeshesMap.clear();
    this.pulseObjects = [];
    this.warningLights = [];

    // Rebuild
    this.buildGeospatialGridModel();

    if (this.map) {
      const anchor = this.getAnchor();
      this.map.setCenter({ lat: anchor.lat, lng: anchor.lng });
      this.map.setZoom(anchor.zoom);
    }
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
        group.add(primaryMesh);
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
        // Register primary mesh and its recursive children for hover checks
        primaryMesh.traverse((child) => {
          if (child instanceof THREE.Mesh) {
            this.hoverableMeshesMap.set(child, asset);
          }
        });
        this.contentGroup.add(group);
      }
    });

    // Conductors and Cables (Power lines)
    assets.filter(a => a.class === 'power_line' || a.class === 'cable').forEach((line) => {
      this.createPowerLineConductor3D(line);
    });

    // Disable frustum culling on ALL child objects in rootGroup so Google Maps doesn't clip them
    this.rootGroup.traverse((child) => {
      child.frustumCulled = false;
    });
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
  private createPowerLineConductor3D(line: InfrastructureAsset) {
    const startPos = this.latLngToMeters(line.coordinates[0].lat, line.coordinates[0].lng);
    const endPos = this.latLngToMeters(line.coordinates[1].lat, line.coordinates[1].lng);

    // Heights (Altitudes) based on class
    const startHeight = line.class === 'power_line' ? 22 : 11;
    const endHeight = line.class === 'power_line' ? 22 : 11;
    const sags = line.class === 'power_line' ? 4 : 1.5; // sagging amplitude

    // Convert start/end coordinates to THREE vectors
    const p1 = new THREE.Vector3(startPos.x, startHeight, startPos.z);
    const p2 = new THREE.Vector3(endPos.x, endHeight, endPos.z);

    // Create realistic curves (multiple phases for transmission towers!)
    const numConductors = line.class === 'power_line' ? 3 : 1; // 3-phase high voltage vs single distribution wire
    const conductorSpacing = line.class === 'power_line' ? 4.5 : 0; // horizontal separation
    
    // Define physical tube dimensions based on asset class
    const isPowerLine = line.class === 'power_line';
    const coreRadius = isPowerLine ? 0.22 : 0.12;
    const glowRadius = isPowerLine ? 0.65 : 0.35;

    // Materials: Dark green core and vibrant neon-green glowing outer jacket
    const coreMat = new THREE.MeshBasicMaterial({
      color: 0x003311, // Much darker, high-contrast forest green core
      side: THREE.DoubleSide
    });

    const glowMat = new THREE.MeshBasicMaterial({
      color: 0x39FF14, // Ultra-vibrant neon green
      transparent: true,
      opacity: 0.35,    // Highly visible glowing envelope
      depthWrite: false, // Prevents transparent sleeve from clipping other depth objects
      side: THREE.DoubleSide
    });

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

      // Midpoint coordinate with parabolic sag
      const midPoint = new THREE.Vector3()
        .addVectors(cp1, cp2)
        .multiplyScalar(0.5);
      midPoint.y -= sags; // lower the height in the middle to represent gravity curve sag

      // Build Quadratic Bezier curve
      const curve = new THREE.QuadraticBezierCurve3(cp1, midPoint, cp2);

      // Render 3D solid core wire and glowing sleeve using highly robust segmented cylinders
      const segmentsCount = 12;
      const points = curve.getPoints(segmentsCount);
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
        this.contentGroup.add(coreMesh);

        // Glow cylinder segment
        const glowGeo = new THREE.CylinderGeometry(glowRadius, glowRadius, segmentDist, 5, 1);
        const glowMesh = new THREE.Mesh(glowGeo, glowMat);
        glowMesh.position.copy(segmentMid);
        glowMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), segmentDir);
        this.contentGroup.add(glowMesh);
      }

      // Add small animated electron pulse particle traveling along the conductor curve
      const pulseGeo = new THREE.SphereGeometry(isPowerLine ? 0.28 : 0.18, 8, 8);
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

      // Register animation handler in pulse loop
      let animProgress = tSeed;
      const animateConductorPulse = () => {
        if (!this.renderer && !this.map) return; // Cleanup boundary
        
        animProgress += 0.003;
        if (animProgress > 1.0) animProgress = 0.0;
        
        const pt = curve.getPoint(animProgress);
        pulse.position.copy(pt);
        
        requestAnimationFrame(animateConductorPulse);
      };
      
      // Delay launch to stagger electrons
      setTimeout(() => {
        animateConductorPulse();
      }, c * 300);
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
