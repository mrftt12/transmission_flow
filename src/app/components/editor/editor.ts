import { Component, inject, signal, computed, effect, ViewChild, ElementRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router, RouterModule } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { MatIconModule } from '@angular/material/icon';
import { ProjectService, Bus, Generator, Load, Line, Transformer } from '../../services/project.service';
import { GridStateService } from '../../services/grid-state.service';
import { AuthService } from '../../services/auth.service';
import { Theme } from '../../services/theme';
import { SpatialViewComponent } from './spatial-view';
import {
  HEATMAP_SCALES,
  finiteMetric,
  heatmapColor,
  heatmapGradient,
  type HeatmapMode,
  worstVoltageMetric,
} from './heatmap.utils';
import {
  createVoltageThicknessDomain,
  voltageThicknessScale,
} from './voltage-thickness.utils';

const VOLTAGE_CLASS_COLORS = [
  '#56B4E9',
  '#E69F00',
  '#009E73',
  '#CC79A7',
  '#F0E442',
  '#0072B2',
  '#D55E00',
  '#8B5CF6',
] as const;

interface SldPoint {
  x: number;
  y: number;
}

interface SldLineRoute {
  points: SldPoint[];
  pointString: string;
  midpoint: SldPoint;
  tangent: SldPoint;
  routed: boolean;
}

interface AxisTransform {
  scale: number;
  offset: number;
}

@Component({
  selector: 'app-editor',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule, MatIconModule, SpatialViewComponent],
  template: `
    <div class="h-screen w-full bg-app-bg text-app-text font-sans flex flex-col overflow-hidden transition-colors duration-300">
      
      <!-- Top Workspace Header -->
      <header class="h-14 flex items-center justify-between px-6 border-b border-app-border bg-app-surface/80 backdrop-blur-md shrink-0">
        <div class="flex items-center gap-4">
          <button routerLink="/dashboard" class="p-1.5 hover:bg-app-surface-hover rounded text-app-muted hover:text-app-text-bright cursor-pointer">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 19l-7-7m0 0l7-7m-7 7h18"/>
            </svg>
          </button>
          <div>
            <h1 class="text-xs font-mono text-app-muted uppercase tracking-widest leading-none">Power System Workspace</h1>
            <div class="flex items-center gap-2 mt-1">
              <span class="text-sm font-bold text-app-text-bright uppercase tracking-tight">{{ gridState.activeProject()?.name || 'Loading Grid...' }}</span>
              <span class="px-1.5 py-0.5 bg-[#4f98a3]/10 border border-[#4f98a3]/30 rounded text-[9px] text-[#4f98a3] font-mono font-medium uppercase">
                Active System
              </span>
            </div>
          </div>
        </div>

        <!-- Telemetry & Actions -->
        <div class="flex items-center gap-6">
          <div class="hidden md:flex gap-4 text-[10px] font-mono text-app-muted">
            <div>BUS_COUNT: <span class="text-app-text-bright">{{ activeData().buses.length }}</span></div>
            <div>LOAD_COUNT: <span class="text-app-text-bright">{{ activeData().loads.length }}</span></div>
            <div>LINE_COUNT: <span class="text-app-text-bright">{{ activeData().lines.length }}</span></div>
          </div>

          <div class="flex items-center gap-2">
            <!-- Theme Toggle Button -->
              <button 
                (click)="theme.toggleTheme()" 
                class="p-2 hover:bg-app-surface-hover text-app-muted hover:text-app-text-bright rounded-lg transition-all cursor-pointer flex items-center justify-center"
                [title]="theme.currentTheme() === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'"
              >
              <mat-icon class="text-[20px] w-5 h-5 flex items-center justify-center">
                {{ theme.currentTheme() === 'dark' ? 'light_mode' : 'dark_mode' }}
              </mat-icon>
            </button>

            <a
              routerLink="/help/overview"
              class="px-2.5 py-1.5 bg-app-surface-hover border border-app-border rounded-lg text-[10px] uppercase font-bold tracking-widest text-app-muted hover:text-app-text-bright hover:border-[#4f98a3] hover:bg-app-surface transition-all cursor-pointer"
            >
              Help
            </a>

            <button 
              (click)="saveProject()"
              [disabled]="projectService.isSavingProject() || !projectService.hasUnsavedChanges()"
              [attr.aria-busy]="projectService.isSavingProject()"
              [attr.data-save-state]="projectService.isSavingProject() ? 'saving' : (projectService.saveError() ? 'error' : (projectService.hasUnsavedChanges() ? 'dirty' : 'saved'))"
              [title]="projectService.saveError() || (projectService.hasUnsavedChanges() ? 'Save network changes' : 'Network state is saved')"
              [class]="'px-3 py-1.5 border text-[10px] uppercase font-bold tracking-widest rounded-md transition-all flex items-center gap-1 ' + (projectService.hasUnsavedChanges() ? 'bg-[#4f98a3] hover:bg-[#3d7f8a] border-[#4f98a3] text-[#071014] cursor-pointer' : 'bg-app-input-bg border-app-border text-app-muted cursor-default')"
              id="save-project-btn"
            >
              @if (projectService.isSavingProject()) {
                <svg class="w-3.5 h-3.5 animate-spin" fill="none" viewBox="0 0 24 24" aria-hidden="true">
                  <circle class="opacity-30" cx="12" cy="12" r="9" stroke="currentColor" stroke-width="3"></circle>
                  <path class="opacity-90" fill="currentColor" d="M21 12a9 9 0 00-9-9v3a6 6 0 016 6h3z"></path>
                </svg>
              } @else {
                <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 7H5a2 2 0 00-2 2v9a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-3m-1 4l-3 3m0 0l-3-3m3 3V4"/>
                </svg>
              }
              {{ projectService.isSavingProject() ? 'Saving' : (projectService.saveError() ? 'Retry Save' : (projectService.hasUnsavedChanges() ? 'Save Changes' : 'Saved')) }}
            </button>
            <div class="w-8 h-8 rounded-full bg-app-surface border border-app-border flex items-center justify-center font-bold text-xs text-[#4f98a3]" [title]="authService.user()?.name">
              {{ authService.user()?.name?.substring(0, 2) || 'EN' }}
            </div>
          </div>
        </div>
      </header>

      <!-- Main Workspace Section -->
      <div class="flex flex-1 overflow-hidden">
        
        <!-- Left Sidebar Toolbar (mxGraph/Library modernization) -->
        <nav class="w-16 flex flex-col items-center py-6 gap-6 border-r border-app-border bg-app-surface shrink-0 transition-colors duration-300">
          <button 
            (click)="setTool('pointer')"
            [class]="getToolClass('pointer')"
            title="Interactive Pointer"
          >
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 15l-2 5L9 9l11 4-5 2zm0 0l5 5"/>
            </svg>
          </button>

          <button 
            (click)="setTool('bus')"
            [class]="getToolClass('bus')"
            title="Place Bus Node"
          >
            <!-- Bus visual -->
            <div class="w-5 h-1 bg-current rounded-full"></div>
          </button>

          <button 
            (click)="setTool('generator')"
            [class]="getToolClass('generator')"
            title="Connect Generator"
          >
            <!-- Gen visual -->
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <circle cx="12" cy="12" r="6" stroke="currentColor" stroke-width="2"/>
              <path stroke-linecap="round" stroke-width="1.5" d="M9 12h6 M12 9v6"/>
            </svg>
          </button>

          <button 
            (click)="setTool('load')"
            [class]="getToolClass('load')"
            title="Connect Electric Load"
          >
            <!-- Load visual -->
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 14l-7 7m0 0l-7-7m7 7V3"/>
            </svg>
          </button>

          <button 
            (click)="setTool('line')"
            [class]="getToolClass('line')"
            title="Draw Transmission Line"
          >
            <!-- Line visual -->
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4l16 16"/>
            </svg>
          </button>

          <button 
            (click)="setTool('transformer')"
            [class]="getToolClass('transformer')"
            title="Draw Transformer"
          >
            <!-- Transformer visual -->
            <svg class="w-6 h-6" viewBox="0 0 24 24" fill="none" stroke="currentColor">
              <circle cx="9" cy="12" r="5" stroke="currentColor" stroke-width="1.5" />
              <circle cx="15" cy="12" r="5" stroke="currentColor" stroke-width="1.5" />
            </svg>
          </button>
        </nav>

        <!-- Dynamic Grid Canvas (Primary SVGs) -->
        <main 
          id="sld-workspace"
          class="sld-workspace flex-1 relative overflow-hidden select-none"
          [attr.data-sld-theme]="theme.currentTheme()"
        >
          <!-- View Mode Switcher HUD -->
          <div class="sld-floating-panel absolute top-4 right-12 p-1 backdrop-blur-md rounded-xl border shadow-xl pointer-events-auto z-30 flex items-center gap-1" id="view-mode-selector-hud">
            <button 
              (click)="viewMode.set('sld')"
              [class]="'px-3 py-1 rounded-lg text-[9px] uppercase font-mono font-bold tracking-wider transition-all cursor-pointer ' + (viewMode() === 'sld' ? 'bg-[#4f98a3] text-gray-950 shadow-[0_0_10px_rgba(79,152,163,0.3)] font-extrabold' : 'sld-mode-button')"
              id="view-mode-sld-btn"
            >
              SLD
            </button>
            <button 
              (click)="viewMode.set('map')"
              [class]="'px-3 py-1 rounded-lg text-[9px] uppercase font-mono font-bold tracking-wider transition-all cursor-pointer ' + (viewMode() === 'map' ? 'bg-[#4f98a3] text-gray-950 shadow-[0_0_10px_rgba(79,152,163,0.3)] font-extrabold' : 'sld-mode-button')"
              id="view-mode-map-btn"
            >
              Map (3D)
            </button>
          </div>

          <!-- Solved-state heatmap selector shared by SLD and Map. -->
          @if (gridState.simulationResults()) {
            <section
            id="heatmap-selector-hud"
            class="sld-floating-panel absolute top-[3.75rem] right-12 z-30 flex items-center gap-1 rounded-lg border p-1 shadow-xl backdrop-blur-md"
            aria-label="Power flow heatmap"
            [attr.data-heatmap-mode]="heatmapMode()"
          >
            <span class="px-2 text-[8px] font-bold tracking-[0.18em] text-[#7BC2CC] font-mono">HEATMAP</span>
            @for (mode of heatmapModes; track mode.value) {
              <button
                type="button"
                [id]="'heatmap-mode-' + mode.value"
                [disabled]="!isHeatmapModeAvailable(mode.value)"
                [attr.aria-pressed]="heatmapMode() === mode.value"
                [title]="heatmapModeTitle(mode.value)"
                [class]="heatmapButtonClass(mode.value)"
                (click)="setHeatmapMode(mode.value)"
              >
                {{ mode.label }}
              </button>
            }
            </section>

            @if (activeHeatmapScale(); as scale) {
              <section
              id="heatmap-legend"
              class="sld-floating-panel absolute top-[6.35rem] right-12 z-30 w-72 rounded-lg border px-2.5 py-2 font-mono shadow-2xl backdrop-blur-md"
              [attr.data-heatmap-mode]="heatmapMode()"
              aria-live="polite"
            >
              <div class="mb-1.5 flex items-start justify-between gap-2">
                <div class="min-w-0" data-heatmap-legend-heading>
                  <div class="sld-strong whitespace-nowrap text-[8px] font-bold tracking-[0.12em]">{{ scale.title }}</div>
                  <div class="mt-0.5 whitespace-nowrap text-[7px] font-semibold tracking-[0.1em] text-[#7BC2CC]">{{ scale.unit }}</div>
                </div>
                <div class="shrink-0 pt-0.5 text-right text-[7px]" data-heatmap-summary>
                  {{ heatmapSummary().count }} · {{ heatmapSummary().range }}
                </div>
              </div>
              <div
                class="sld-divider h-2 rounded-sm border shadow-[0_0_9px_rgba(79,152,163,0.16)]"
                [style.background]="activeHeatmapGradient()"
                data-heatmap-gradient
              ></div>
              <div class="sld-strong mt-1 flex justify-between text-[7px] font-semibold">
                @for (stop of scale.stops; track stop.value) {
                  <span>{{ stop.label }}</span>
                }
              </div>
              </section>
            }
          }

          @if (viewMode() === 'sld') {
          <!-- SLD Navigation Guide / Control overlay at top-left of the canvas (only if viewMode is sld) -->
          <div class="sld-floating-panel sld-navigation absolute top-4 left-4 p-3 backdrop-blur-md rounded-xl border shadow-xl pointer-events-auto z-10 flex flex-col gap-2 font-mono text-[9px] select-none">
            <div class="sld-strong font-bold uppercase text-[8px] tracking-wider">SLD NAVIGATION</div>
            <div class="flex items-center gap-1.5"><span class="sld-strong font-bold">Left/Right Click + Drag</span> Pan Canvas</div>
            <div class="flex items-center gap-1.5"><span class="sld-strong font-bold">Scroll Wheel</span> Zoom In/Out</div>
            <div class="sld-divider flex items-center gap-1.5 mt-1 border-t pt-1.5">
              <button (click)="zoomSld(1.2)" class="sld-control px-1.5 py-0.5 rounded cursor-pointer font-bold">+</button>
              <button (click)="zoomSld(0.8)" class="sld-control px-1.5 py-0.5 rounded cursor-pointer font-bold">-</button>
              <button (click)="resetSldView()" class="sld-control px-1.5 py-0.5 rounded cursor-pointer text-[8px]">Reset</button>
              <button
                (click)="toggleSldLabels()"
                [attr.aria-pressed]="!showSldLabels()"
                [title]="showSldLabels() ? 'Hide SLD labels' : 'Show SLD labels'"
                class="sld-control px-1.5 py-0.5 rounded cursor-pointer text-[8px]"
                id="toggle-sld-labels-btn"
              >
                {{ showSldLabels() ? 'Hide Labels' : 'Show Labels' }}
              </button>
              <span class="sld-strong ml-auto font-bold">{{ (sldZoom() * 100).toFixed(0) }}%</span>
            </div>
            @if (sldLineGeometryStats().routed > 0) {
              <div
                id="line-geometry-status"
                class="sld-divider flex items-center justify-between gap-4 border-t pt-1.5 text-[8px] tracking-[0.12em]"
                [attr.data-routed-lines]="sldLineGeometryStats().routed"
                [attr.data-total-lines]="sldLineGeometryStats().total"
              >
                <span>LINE GEO</span>
                <span class="font-bold text-[#7BC2CC]">
                  {{ sldLineGeometryStats().routed }} / {{ sldLineGeometryStats().total }}
                </span>
              </div>
            }
            @if (isThreePhaseDistributionGrid() && heatmapMode() === 'off') {
              <section
                class="sld-divider mt-0.5 border-t pt-2 max-w-60"
                id="voltage-class-legend"
                aria-label="Voltage class legend"
              >
                <div class="sld-strong mb-1.5 text-[8px] font-bold tracking-[0.16em]">VOLTAGE CLASS</div>
                <div class="flex flex-wrap gap-x-3 gap-y-1.5">
                  @for (voltageClass of voltageClasses(); track voltageClass.kv) {
                    <div
                      class="flex items-center gap-1.5 text-[8px]"
                      [attr.data-voltage-class]="voltageClass.value"
                    >
                      <span
                        class="h-2 w-2 shrink-0 rounded-full border border-white/25 shadow-[0_0_5px_currentColor]"
                        [style.background-color]="voltageClass.color"
                        [style.color]="voltageClass.color"
                      ></span>
                      <span>{{ voltageClass.label }}</span>
                    </div>
                  }
                </div>
              </section>
            }
          </div>

          <!-- Interactive Power Grid SVG -->
          <svg 
            #canvasSvg 
            class="w-full h-full cursor-crosshair focus:outline-none overflow-hidden"
            (pointermove)="onCanvasMouseMove($event)"
            (pointerup)="onCanvasMouseUp($event)"
            (pointerdown)="onCanvasMouseDown($event)"
            (mouseleave)="onCanvasMouseLeave()"
            (wheel)="$event.preventDefault(); onCanvasWheel($event)"
            (click)="onCanvasClick($event)"
            (keydown)="onCanvasKeyDown($event)"
            tabindex="0"
            aria-label="Power Grid Interactive Canvas"
          >
            <!-- A wrapper <g> to apply zoom and translate transforms -->
            <g
              [attr.transform]="'translate(' + sldPanX() + ',' + sldPanY() + ') scale(' + sldZoom() + ')'"
              [class.sld-labels-hidden]="!showSldLabels()"
              id="sld-canvas-content"
            >
            
            <!-- Grid Lines Connections -->
            @for (line of activeData().lines; track line.id) {
              @let route = sldLineRoutes().get(line.id);
              <g
                (click)="selectElement($event, 'line', line.id)"
                class="group cursor-pointer"
                [attr.data-line-id]="line.id"
                [attr.data-voltage-class]="getLineVoltageClass(line)"
                [attr.data-nominal-kv]="getLineBaseKv(line)"
                [attr.data-voltage-scale]="getLineVoltageScale(line)"
                [attr.data-line-geometry]="route?.routed ? 'stored' : 'fallback'"
                [attr.data-heatmap-mode]="heatmapMode()"
                [attr.data-heatmap-value]="getLineHeatmapValue(line)"
              >
                @if (route) {
                  @let lineColor = getLineStroke(line);
                  <!-- Hover active indicator -->
                  <polyline
                    [attr.points]="route.pointString"
                    stroke="transparent" stroke-width="12"
                    fill="none"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    [attr.data-line-routed]="route.routed"
                  />
                  @if (selectedId() === line.id) {
                    <polyline
                      [attr.points]="route.pointString"
                      stroke="var(--sld-selection)"
                      stroke-width="7"
                      opacity="0.55"
                      fill="none"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                      pointer-events="none"
                      data-selection-outline="true"
                    />
                  }
                  <polyline
                    [attr.points]="route.pointString"
                    [attr.stroke]="lineColor"
                    [attr.stroke-width]="getSldLineWidth(line)"
                    [attr.opacity]="selectedId() === line.id ? 1 : getHeatmapOpacity('line', getLineHeatmapValue(line))"
                    [attr.data-heatmap-color]="lineColor"
                    [attr.data-heatmap-value]="getLineHeatmapValue(line)"
                    data-line-conductor="true"
                    [attr.data-line-routed]="route.routed"
                    fill="none"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    class="transition-all"
                    [attr.stroke-dasharray]="line.solved_p_flow && line.solved_p_flow > 0 ? '4' : 'none'"
                  />
                  
                  <!-- Flow direction indicator -->
                  @if (line.solved_p_flow && line.solved_p_flow !== 0) {
                    @let flowVal = line.solved_p_flow;
                    <!-- Arrow symbol -->
                    <polygon 
                      [attr.points]="getArrowPoints(route.midpoint.x, route.midpoint.y, route.tangent.x, route.tangent.y)"
                      [attr.fill]="lineColor"
                      [attr.opacity]="getHeatmapLabelOpacity('line')"
                    />
                    <text 
                      [attr.x]="route.midpoint.x + 10"
                      [attr.y]="route.midpoint.y - 10"
                      [attr.fill]="lineColor"
                      [attr.opacity]="getHeatmapLabelOpacity('line')"
                      class="text-[9px] font-mono font-bold"
                      data-flow-telemetry="true"
                    >
                      {{ flowVal.toFixed(1) }} MW
                    </text>
                  }
                }
              </g>
            }

            <!-- Transformers Connections -->
            @for (tf of activeData().transformers; track tf.id) {
              @let transformerColor = getTransformerStroke(tf);
              <g
                (click)="selectElement($event, 'transformer', tf.id)"
                class="group cursor-pointer"
                [attr.data-transformer-id]="tf.id"
                [attr.data-heatmap-mode]="heatmapMode()"
                [attr.data-heatmap-value]="getTransformerHeatmapValue(tf)"
                [attr.data-heatmap-color]="transformerColor"
                [attr.opacity]="selectedId() === tf.id ? 1 : getHeatmapOpacity('transformer', getTransformerHeatmapValue(tf))"
              >
                @if (getBusCoords(tf.from_bus) && getBusCoords(tf.to_bus)) {
                  @let from = getBusCoords(tf.from_bus)!;
                  @let to = getBusCoords(tf.to_bus)!;
                  @let midX = (from.x + to.x) / 2;
                  @let midY = (from.y + to.y) / 2;

                  <line 
                    [attr.x1]="from.x" [attr.y1]="from.y" 
                    [attr.x2]="to.x" [attr.y2]="to.y" 
                    [attr.stroke]="transformerColor"
                    [attr.stroke-width]="heatmapMode() === 'transformer' ? 3.5 : 1.5"
                    data-transformer-connector="true"
                  />

                  <!-- Interlocked circles -->
                  @if (heatmapMode() === 'transformer' && getTransformerHeatmapValue(tf) !== null) {
                    <circle
                      [attr.cx]="midX"
                      [attr.cy]="midY"
                      r="14"
                      fill="none"
                      [attr.stroke]="transformerColor"
                      stroke-width="6"
                      opacity="0.24"
                      pointer-events="none"
                      data-transformer-heatmap-halo="true"
                    />
                  }
                  @if (selectedId() === tf.id) {
                    <circle [attr.cx]="midX" [attr.cy]="midY" r="13" fill="none" stroke="var(--sld-selection)" stroke-width="1.25" opacity="0.85" data-selection-outline="true"/>
                  }
                  <circle [attr.cx]="midX - 5" [attr.cy]="midY" r="8" fill="var(--sld-equipment-fill)" [attr.stroke]="transformerColor" [attr.stroke-width]="heatmapMode() === 'transformer' ? 3 : 1.5" data-transformer-glyph="true"/>
                  <circle [attr.cx]="midX + 5" [attr.cy]="midY" r="8" fill="none" [attr.stroke]="transformerColor" [attr.stroke-width]="heatmapMode() === 'transformer' ? 3 : 1.5" data-transformer-glyph="true"/>
                  
                  <text [attr.x]="midX - 18" [attr.y]="midY - 12" fill="#4f98a3" class="text-[8px] font-mono">
                    TAP: {{ tf.tap }}
                  </text>
                }
              </g>
            }

            <!-- Generators -->
            @for (gen of activeData().generators; track gen.id) {
              <g class="cursor-pointer" (click)="selectElement($event, 'generator', gen.id)">
                @if (getBusCoords(gen.bus_id)) {
                  @let bus = getBusCoords(gen.bus_id)!;
                  @let genY = bus.y - 45;
                  <!-- Connected line -->
                  <line [attr.x1]="bus.x" [attr.y1]="bus.y" [attr.x2]="bus.x" [attr.y2]="genY" stroke="#22dae3" stroke-width="1.5"/>
                  <!-- Circle wrapper -->
                  <circle [attr.cx]="bus.x" [attr.cy]="genY" r="14" fill="var(--sld-equipment-fill)" [attr.stroke]="selectedId() === gen.id ? '#4f98a3' : '#22dae3'" stroke-width="2"/>
                  <!-- Sine wave symbol inside generator -->
                  <path [attr.d]="'M ' + (bus.x - 7) + ' ' + genY + ' Q ' + (bus.x - 3.5) + ' ' + (genY - 6) + ' ' + bus.x + ' ' + genY + ' T ' + (bus.x + 7) + ' ' + genY" stroke="#22dae3" stroke-width="1.5" fill="none" />
                  <text [attr.x]="bus.x + 18" [attr.y]="genY + 4" fill="#22dae3" class="text-[9px] font-mono font-semibold">
                    G: {{ gen.p_mw }} MW
                  </text>
                }
              </g>
            }

            <!-- Loads -->
            @for (ld of activeData().loads; track ld.id) {
              <g
                class="cursor-pointer"
                (click)="selectElement($event, 'load', ld.id)"
                [attr.data-load-id]="ld.id"
                [attr.opacity]="getPeripheralTelemetryOpacity(ld.id)"
              >
                @if (getBusCoords(ld.bus_id)) {
                  @let bus = getBusCoords(ld.bus_id)!;
                  @let loadY = bus.y + 40;
                  <!-- Connected line -->
                  <line [attr.x1]="bus.x" [attr.y1]="bus.y" [attr.x2]="bus.x" [attr.y2]="loadY - 10" stroke="#ff5f5f" stroke-width="1.5"/>
                  <!-- Arrow symbol for load demand down -->
                  <polygon 
                    [attr.points]="(bus.x) + ',' + (loadY) + ' ' + (bus.x - 6) + ',' + (loadY - 10) + ' ' + (bus.x + 6) + ',' + (loadY - 10)" 
                    fill="#ff5f5f" 
                    [attr.stroke]="selectedId() === ld.id ? '#4f98a3' : 'none'"
                    stroke-width="1.5"
                  />
                  <text [attr.x]="bus.x + 12" [attr.y]="loadY - 2" fill="#ff5f5f" class="text-[9px] font-mono font-semibold">
                    L: {{ ld.p_mw }} MW
                  </text>
                }
              </g>
            }

            <!-- Bus Bars nodes -->
            @for (bus of activeData().buses; track bus.id) {
              @let coords = getBusCoords(bus.id)!;
              @let busColor = getBusFill(bus);
              <g
                class="cursor-pointer"
                [attr.data-bus-id]="bus.id"
                [attr.data-voltage-class]="getBusVoltageClass(bus)"
                [attr.data-nominal-kv]="getBusNominalKv(bus)"
                [attr.data-voltage-scale]="getBusVoltageScale(bus)"
                [attr.data-heatmap-mode]="heatmapMode()"
                [attr.data-heatmap-value]="getBusHeatmapValue(bus)"
                [attr.data-heatmap-color]="busColor"
                [attr.opacity]="selectedId() === bus.id ? 1 : getHeatmapOpacity('bus', getBusHeatmapValue(bus))"
              >
                <!-- Interactive drag area (transparent overlay) -->
                <rect 
                  [attr.x]="coords.x - 30" 
                  [attr.y]="coords.y - 12" 
                  width="60" 
                  height="24" 
                  fill="transparent"
                  pointer-events="all"
                  class="cursor-move"
                  (pointerdown)="onBusMouseDown($event, bus)"
                  (click)="selectElement($event, 'bus', bus.id)"
                />
                
                <!-- Dense networks use compact illuminated sphere symbols. -->
                @if (useSphericalBusSymbols()) {
                  <g
                    data-bus-symbol="sphere"
                    [attr.data-nominal-kv]="getBusNominalKv(bus)"
                    [attr.data-voltage-scale]="getBusVoltageScale(bus)"
                    pointer-events="none"
                  >
                    @if (selectedId() === bus.id) {
                      <circle
                        [attr.cx]="coords.x"
                        [attr.cy]="coords.y"
                        r="9"
                        fill="none"
                        stroke="var(--sld-selection)"
                        stroke-width="1.25"
                        opacity="0.9"
                        data-selection-outline="true"
                      />
                    }
                    <circle
                      [attr.cx]="coords.x"
                      [attr.cy]="coords.y"
                      [attr.r]="getSldBusSphereRadius(bus)"
                      [attr.fill]="busColor"
                      stroke="var(--sld-equipment-edge)"
                      stroke-width="1.25"
                      data-bus-geometry="true"
                    />
                    <circle
                      [attr.cx]="coords.x - 1.8"
                      [attr.cy]="coords.y - 1.8"
                      r="1.5"
                      fill="#FFFFFF"
                      opacity="0.72"
                    />
                  </g>
                } @else {
                  @let barHeight = getSldBusBarHeight(bus);
                  @if (selectedId() === bus.id) {
                    <rect
                      [attr.x]="coords.x - 26"
                      [attr.y]="coords.y - 6"
                      width="52"
                      height="12"
                      rx="2"
                      fill="none"
                      stroke="var(--sld-selection)"
                      stroke-width="1.25"
                      opacity="0.9"
                      pointer-events="none"
                      data-selection-outline="true"
                    />
                  }
                  <rect
                    [attr.x]="coords.x - 24"
                    [attr.y]="coords.y - barHeight / 2"
                    width="48"
                    [attr.height]="barHeight"
                    [attr.fill]="busColor"
                    [attr.stroke]="heatmapMode() === 'voltage' ? busColor : 'none'"
                    [attr.stroke-width]="heatmapMode() === 'voltage' ? 1.5 : 0"
                    [attr.data-bus-heatmap-emphasis]="heatmapMode() === 'voltage' ? 'true' : null"
                    [attr.data-nominal-kv]="getBusNominalKv(bus)"
                    [attr.data-voltage-scale]="getBusVoltageScale(bus)"
                    [attr.data-bus-bar-height]="barHeight"
                    [style.filter]="heatmapMode() === 'voltage' ? 'drop-shadow(0 0 3px ' + busColor + ')' : null"
                    data-bus-symbol="bar"
                    data-bus-geometry="true"
                    class="transition-all"
                  />
                }

                <!-- Bus Label -->
                @if (!isThreePhaseGrid()) {
                  <text 
                    [attr.x]="coords.x" 
                    [attr.y]="coords.y + 14"
                    fill="var(--sld-label)"
                    class="text-[9px] font-bold text-center font-mono uppercase tracking-wider"
                    text-anchor="middle"
                  >
                    {{ bus.id }}
                  </text>
                }

                <!-- Calculated Volts visual flag -->
                @if (bus.v_mag !== undefined || bus.vm_a !== undefined) {
                  @if (isThreePhaseGrid()) {
                    <text
                      [attr.x]="coords.x"
                      [attr.y]="coords.y - 8"
                      fill="#22dae3"
                      [attr.opacity]="getVoltageAnnotationOpacity()"
                      class="text-[7.5px] font-mono font-bold"
                      text-anchor="middle"
                      data-voltage-annotation="true"
                    >
                      {{ bus.vm_a?.toFixed(3) ?? bus.v_mag?.toFixed(3) }}/{{ bus.vm_b?.toFixed(3) ?? bus.v_mag?.toFixed(3) }}/{{ bus.vm_c?.toFixed(3) ?? bus.v_mag?.toFixed(3) }} pu
                    </text>
                  } @else if (bus.v_mag !== undefined) {
                    <text
                      [attr.x]="coords.x"
                      [attr.y]="coords.y - 8"
                      [attr.fill]="bus.v_mag < 0.95 ? '#ffb040' : (bus.v_mag > 1.05 ? '#ff5f5f' : '#22dae3')"
                      [attr.opacity]="getVoltageAnnotationOpacity()"
                      class="text-[8px] font-mono font-bold"
                      text-anchor="middle"
                      data-voltage-annotation="true"
                    >
                      {{ bus.v_mag.toFixed(3) }} pu
                    </text>
                  }
                }
              </g>
            }

            <!-- Line drawing shadow preview -->
            @if (drawingLineFrom() && getBusCoords(drawingLineFrom()!)) {
              @let firstBus = getBusCoords(drawingLineFrom()!)!;
              <line 
                [attr.x1]="firstBus.x" 
                [attr.y1]="firstBus.y" 
                [attr.x2]="mouseX()" 
                [attr.y2]="mouseY()" 
                stroke="#4f98a3" 
                stroke-width="1.5" 
                stroke-dasharray="4,4"
              />
            }
            </g>
          </svg>
          } @else {
            <!-- Beautiful High-Fidelity 3D Spatial Maps View (Google Maps + WebGL + ThreeJS) -->
            <app-spatial-view
              class="w-full h-full block animate-fade-in"
              [heatmapMode]="heatmapMode()"
              [attr.data-heatmap-mode]="heatmapMode()"
            ></app-spatial-view>
          }

          <!-- Toggle East Pane Button -->
          <button 
            (click)="toggleEast()"
            class="sld-floating-panel sld-pane-toggle absolute right-0 top-1/2 -translate-y-1/2 w-5 h-12 backdrop-blur-md border border-r-0 rounded-l-md flex items-center justify-center cursor-pointer z-20 transition-all duration-200"
            [title]="eastCollapsed() ? 'Expand Properties Panel' : 'Collapse Properties Panel'"
            id="toggle-east-btn"
          >
            <svg 
              class="w-3.5 h-3.5 transition-transform duration-300" 
              [class.rotate-180]="eastCollapsed()"
              fill="none" 
              stroke="currentColor" 
              viewBox="0 0 24 24"
            >
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M15 19l-7-7 7-7"/>
            </svg>
          </button>

          <!-- Toggle South Pane Button -->
          <button 
            (click)="toggleSouth()"
            class="sld-floating-panel sld-pane-toggle absolute bottom-0 left-1/2 -translate-x-1/2 w-16 h-5 backdrop-blur-md border border-b-0 rounded-t-md flex items-center justify-center cursor-pointer z-20 transition-all duration-200"
            [title]="southCollapsed() ? 'Expand Results Panel' : 'Collapse Results Panel'"
            id="toggle-south-btn"
          >
            <svg 
              class="w-3.5 h-3.5 transition-transform duration-300" 
              [class.rotate-180]="!southCollapsed()"
              fill="none" 
              stroke="currentColor" 
              viewBox="0 0 24 24"
            >
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M19 15l-7-7-7 7"/>
            </svg>
          </button>
        </main>

        <!-- Right Side Panel Bento Tabs -->
        <aside 
          id="sld-east-pane"
          class="editor-themed-pane transition-all duration-300 ease-in-out border-app-border bg-app-surface text-app-text flex flex-col shrink-0 overflow-hidden"
          [class.w-80]="!eastCollapsed()"
          [class.w-0]="eastCollapsed()"
          [class.border-l]="!eastCollapsed()"
        >
          
          <!-- Tab Headers -->
          <nav class="h-11 flex border-b border-app-border shrink-0">
            <button 
              (click)="activeTab.set('sim')"
              [class]="'flex-1 text-[10px] uppercase font-bold tracking-widest border-b-2 transition-all cursor-pointer ' + (activeTab() === 'sim' ? 'border-[#4f98a3] text-[#4f98a3]' : 'border-transparent text-app-muted hover:text-app-text-bright')"
            >
              Simulate
            </button>
            <button 
              (click)="activeTab.set('props')"
              [class]="'flex-1 text-[10px] uppercase font-bold tracking-widest border-b-2 transition-all cursor-pointer ' + (activeTab() === 'props' ? 'border-[#4f98a3] text-[#4f98a3]' : 'border-transparent text-app-muted hover:text-app-text-bright')"
            >
              Properties
            </button>
            <button 
              (click)="activeTab.set('settings')"
              [class]="'flex-1 text-[10px] uppercase font-bold tracking-widest border-b-2 transition-all cursor-pointer ' + (activeTab() === 'settings' ? 'border-[#4f98a3] text-[#4f98a3]' : 'border-transparent text-app-muted hover:text-app-text-bright')"
            >
              Settings
            </button>
          </nav>

          <!-- Tab Contents -->
          <div class="flex-1 p-4 overflow-y-auto select-text scrollbar-none">
            
            <!-- Tab 1: Simulations -->
            @if (activeTab() === 'sim') {
              <div class="space-y-6">
                <div>
                  <h3 class="text-xs font-bold text-app-text-bright uppercase tracking-wider mb-2">Steady State Analysis</h3>
                  <p class="text-[11px] text-app-muted">Launch numerical load flows or static contingency envelopes on the currently connected active grid canvas.</p>
                </div>

                <div class="space-y-3">
                  <button 
                    (click)="runSolver('powerflow')"
                    [disabled]="gridState.isSimulating()"
                    class="w-full py-2 bg-[#4f98a3] hover:bg-[#3d7f8a] disabled:opacity-50 text-[#0A0C0E] text-[10px] uppercase font-bold tracking-wider rounded-md flex items-center justify-center gap-1.5 transition-all cursor-pointer"
                  >
                    @if (gridState.isSimulating()) {
                      <svg class="animate-spin h-3 w-3 text-[#0A0C0E]" fill="none" viewBox="0 0 24 24">
                        <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                        <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                      </svg>
                      Solving Grid...
                    } @else {
                      Run Load Flow
                    }
                  </button>

                  <button 
                    (click)="runSolver('threephase-powerflow')"
                    [disabled]="gridState.isSimulating()"
                    class="w-full py-2 bg-app-input-bg border border-app-border text-[10px] uppercase font-bold tracking-wider rounded-md text-[#4f98a3] hover:bg-app-surface-hover hover:border-[#4f98a3] transition-all cursor-pointer flex items-center justify-center gap-1.5"
                  >
                    Three-Phase Unbalanced Flow
                  </button>

                  <button 
                    (click)="runSolver('opf')"
                    [disabled]="gridState.isSimulating()"
                    class="w-full py-2 bg-app-input-bg border border-app-border text-[10px] uppercase font-bold tracking-wider rounded-md text-[#4f98a3] hover:bg-app-surface-hover hover:border-[#4f98a3] transition-all cursor-pointer"
                  >
                    Optimal Power Flow (OPF)
                  </button>

                  <button 
                    (click)="runSolver('short-circuit')"
                    [disabled]="gridState.isSimulating()"
                    class="w-full py-2 bg-app-input-bg border border-app-border text-[10px] uppercase font-bold tracking-wider rounded-md text-[#4f98a3] hover:bg-app-surface-hover hover:border-[#4f98a3] transition-all cursor-pointer"
                  >
                    Short-Circuit Analysis
                  </button>

                  <button 
                    (click)="runSolver('contingency')"
                    [disabled]="gridState.isSimulating()"
                    class="w-full py-2 bg-app-input-bg border border-app-border text-[10px] uppercase font-bold tracking-wider rounded-md text-[#4f98a3] hover:bg-app-surface-hover hover:border-[#4f98a3] transition-all cursor-pointer"
                  >
                    N-1 Contingency Analysis
                  </button>

                  <div class="pt-4 border-t border-app-border">
                    <div class="text-[10px] uppercase text-app-muted font-bold mb-3 tracking-wider">Parameters</div>
                    <div class="space-y-3">
                      <div>
                        <label for="tolerance" class="block text-[9px] text-app-muted mb-1">TOLERANCE (P.U.)</label>
                        <input id="tolerance" type="text" [(ngModel)]="tolerance" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs font-mono text-[#4f98a3]">
                      </div>
                      <div>
                        <label for="max-iterations" class="block text-[9px] text-app-muted mb-1">MAX ITERATIONS</label>
                        <input id="max-iterations" type="number" [(ngModel)]="maxIterations" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs font-mono text-[#4f98a3]">
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            }

            <!-- Tab 2: Properties Editor -->
            @if (activeTab() === 'props') {
              <div>
                <h3 class="text-xs font-bold text-app-text-bright uppercase tracking-wider mb-4">Component Properties</h3>
                
                @if (selectedElementData()) {
                  <div class="space-y-4">
                    <div class="p-3 bg-app-surface-hover/40 border border-app-border rounded-lg">
                      <div class="text-[10px] text-[#4f98a3] font-mono font-bold uppercase">{{ selectedType() }} Entity</div>
                      <div class="text-base font-bold text-app-text-bright uppercase mt-1">{{ selectedId() }}</div>
                    </div>

                    <!-- Bus Specific Inputs -->
                    @if (selectedType() === 'bus' && selectedBus(); as bus) {
                      <div>
                        <label for="bus-name" class="block text-[9px] text-app-muted mb-1 uppercase">Bus Name</label>
                        <input id="bus-name" type="text" [(ngModel)]="bus.name" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright">
                      </div>
                      <div>
                        <label for="bus-type" class="block text-[9px] text-app-muted mb-1 uppercase">Bus Type</label>
                        <select id="bus-type" [(ngModel)]="bus.type" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright">
                          <option value="slack">Slack / Swing Node</option>
                          <option value="pq">PQ / Demand Node</option>
                          <option value="pv">PV / Generator Node</option>
                        </select>
                      </div>
                      <div>
                        <label for="bus-kv" class="block text-[9px] text-app-muted mb-1 uppercase">Base KV Rating</label>
                        <input id="bus-kv" type="number" [(ngModel)]="bus.base_kv" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>

                      <!-- Calculated Flow/SC Telemetry -->
                      <div class="pt-2 border-t border-app-border space-y-2 mt-2">
                        <div class="text-[9px] font-mono text-[#4f98a3] uppercase font-bold tracking-wider">Solver Telemetry</div>
                        <div class="grid grid-cols-2 gap-2 text-xs">
                          <div class="p-2 bg-app-surface-hover/40 border border-app-border rounded">
                            <div class="text-[8px] text-app-muted uppercase">Voltage</div>
                            <div class="font-mono text-app-text-bright mt-0.5">{{ bus.v_mag !== undefined ? bus.v_mag.toFixed(3) : '1.000' }} <span class="text-[9px] text-app-muted">p.u.</span></div>
                          </div>
                          <div class="p-2 bg-app-surface-hover/40 border border-app-border rounded">
                            <div class="text-[8px] text-app-muted uppercase">Angle</div>
                            <div class="font-mono text-app-text-bright mt-0.5">{{ bus.v_ang !== undefined ? bus.v_ang.toFixed(1) : '0.0' }}°</div>
                          </div>
                        </div>

                        @if (bus.vm_a !== undefined || bus.imbalance_percent !== undefined) {
                          <div class="p-2.5 bg-blue-950/20 border border-[#4f98a3]/20 rounded-lg space-y-2 mt-2">
                            <div class="flex items-center gap-1">
                              <div class="text-[8px] text-[#4f98a3] uppercase font-mono font-bold tracking-wider">Three-Phase Voltages</div>
                            </div>
                            <div class="grid grid-cols-3 gap-1.5 font-mono text-[10px]">
                              <div>
                                <div class="text-[7px] text-app-muted uppercase">Phase A</div>
                                <div class="text-app-text-bright mt-0.5">{{ bus.vm_a?.toFixed(3) }} pu</div>
                                <div class="text-[8px] text-app-muted">{{ bus.va_a?.toFixed(1) }}°</div>
                              </div>
                              <div>
                                <div class="text-[7px] text-app-muted uppercase">Phase B</div>
                                <div class="text-app-text-bright mt-0.5">{{ bus.vm_b?.toFixed(3) }} pu</div>
                                <div class="text-[8px] text-app-muted">{{ bus.va_b?.toFixed(1) }}°</div>
                              </div>
                              <div>
                                <div class="text-[7px] text-app-muted uppercase">Phase C</div>
                                <div class="text-app-text-bright mt-0.5">{{ bus.vm_c?.toFixed(3) }} pu</div>
                                <div class="text-[8px] text-app-muted">{{ bus.va_c?.toFixed(1) }}°</div>
                              </div>
                            </div>
                            @if (bus.imbalance_percent !== undefined) {
                              <div class="pt-1.5 border-t border-app-border flex justify-between items-center text-[9px] font-mono">
                                <span class="text-app-muted uppercase">Phase Imbalance</span>
                                <span class="text-app-text-bright font-bold">{{ bus.imbalance_percent.toFixed(2) }}%</span>
                              </div>
                            }
                          </div>
                        }

                        @if (bus.sc_ka !== undefined && bus.sc_mva !== undefined) {
                          <div class="p-2.5 bg-yellow-950/20 border border-yellow-500/20 rounded-lg">
                            <div class="flex items-center gap-1 mb-1.5">
                              <mat-icon class="text-[14px] w-3.5 h-3.5 text-yellow-500">flash_on</mat-icon>
                              <div class="text-[8px] text-yellow-400 uppercase font-mono font-bold tracking-wider">Symmetrical Fault Duty</div>
                            </div>
                            <div class="grid grid-cols-2 gap-1.5 font-mono">
                              <div>
                                <div class="text-[7px] text-app-muted uppercase">Fault Current</div>
                                <div class="text-xs font-bold text-app-text-bright mt-0.5">{{ bus.sc_ka.toFixed(2) }} <span class="text-[9px] font-normal text-app-muted">kA</span></div>
                              </div>
                              <div>
                                <div class="text-[7px] text-app-muted uppercase">Fault Power</div>
                                <div class="text-xs font-bold text-app-text-bright mt-0.5">{{ bus.sc_mva.toFixed(1) }} <span class="text-[9px] font-normal text-app-muted">MVA</span></div>
                              </div>
                            </div>
                          </div>
                        }
                      </div>
                    }

                    <!-- Generator inputs -->
                    @if (selectedType() === 'generator' && selectedGenerator(); as gen) {
                      <div>
                        <label for="gen-p" class="block text-[9px] text-app-muted mb-1 uppercase">Active Power Setpoint (MW)</label>
                        <input id="gen-p" type="number" [(ngModel)]="gen.p_mw" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                      <div>
                        <label for="gen-q" class="block text-[9px] text-app-muted mb-1 uppercase">Reactive Output limit (MVAR)</label>
                        <input id="gen-q" type="number" [(ngModel)]="gen.q_mvar" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                    }

                    <!-- Load inputs -->
                    @if (selectedType() === 'load' && selectedLoad(); as load) {
                      <div>
                        <label for="load-p" class="block text-[9px] text-app-muted mb-1 uppercase">Real Load Consumption (MW)</label>
                        <input id="load-p" type="number" [(ngModel)]="load.p_mw" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                      <div>
                        <label for="load-q" class="block text-[9px] text-app-muted mb-1 uppercase">Reactive Load Consumption (MVAR)</label>
                        <input id="load-q" type="number" [(ngModel)]="load.q_mvar" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                    }

                    <!-- Line inputs -->
                    @if (selectedType() === 'line' && selectedLine(); as line) {
                      <div>
                        <label for="line-r" class="block text-[9px] text-app-muted mb-1 uppercase">Resistance R (P.U.)</label>
                        <input id="line-r" type="number" step="0.001" [(ngModel)]="line.r_pu" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                      <div>
                        <label for="line-x" class="block text-[9px] text-app-muted mb-1 uppercase">Reactance X (P.U.)</label>
                        <input id="line-x" type="number" step="0.001" [(ngModel)]="line.x_pu" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                      <div>
                        <label for="line-len" class="block text-[9px] text-app-muted mb-1 uppercase">Line Length (KM)</label>
                        <input id="line-len" type="number" [(ngModel)]="line.length_km" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                    }

                    <!-- Transformer inputs -->
                    @if (selectedType() === 'transformer' && selectedTransformer(); as tf) {
                      <div>
                        <label for="tf-x" class="block text-[9px] text-app-muted mb-1 uppercase">Reactance X_TF (P.U.)</label>
                        <input id="tf-x" type="number" step="0.001" [(ngModel)]="tf.x_pu" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                      <div>
                        <label for="tf-tap" class="block text-[9px] text-app-muted mb-1 uppercase">Tap Ratio</label>
                        <input id="tf-tap" type="number" step="0.01" [(ngModel)]="tf.tap" (change)="onPropChange()" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs text-app-text-bright font-mono">
                      </div>
                    }

                    <button 
                      (click)="deleteElement(selectedType()!, selectedId()!)"
                      class="w-full py-2 bg-red-950/40 hover:bg-red-900/50 border border-red-500/30 text-xs uppercase tracking-wider font-bold text-red-400 rounded-lg cursor-pointer transition-all flex items-center justify-center gap-2"
                    >
                      <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/>
                      </svg>
                      Delete Component
                    </button>
                  </div>
                } @else {
                  <div class="text-center py-8 bg-app-surface-hover/30 border border-app-border rounded-xl">
                    <svg class="w-10 h-10 text-app-muted mx-auto mb-2" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/>
                    </svg>
                    <p class="text-xs text-app-muted font-semibold uppercase tracking-wider">No Element Selected</p>
                    <p class="text-[10px] text-app-muted mt-1">Select the pointer tool and click any component on the grid to manage parameters.</p>
                  </div>
                }
              </div>
            }

            <!-- Tab 3: Settings -->
            @if (activeTab() === 'settings') {
              <div class="space-y-4">
                <h3 class="text-xs font-bold text-app-text-bright uppercase tracking-wider">Grid Settings</h3>
                
                <div>
                  <label for="api-endpoint" class="block text-[9px] text-app-muted mb-1 uppercase">Simulation Solver Endpoint</label>
                  <input id="api-endpoint" type="text" [(ngModel)]="apiEndpoint" class="w-full bg-app-input-bg border border-app-border rounded p-2 text-xs font-mono text-[#4f98a3]">
                </div>

                <div class="p-4 bg-app-surface-hover/40 border border-app-border rounded-xl space-y-3">
                  <div class="text-[10px] text-app-muted font-bold uppercase tracking-wider">Cloud Synchronizations</div>
                  
                  <div class="flex items-center justify-between">
                    <span class="text-xs text-app-text-bright">Google Drive Backup</span>
                    <button 
                      (click)="toggleGoogleDrive()"
                      [class]="'px-2.5 py-1 text-[9px] uppercase font-bold rounded transition-all cursor-pointer ' + (googleDriveConnected() ? 'bg-green-500/10 border border-green-500/30 text-green-400' : 'bg-app-input-bg border border-app-border text-app-muted hover:text-app-text-bright')"
                    >
                      {{ googleDriveConnected() ? 'Linked' : 'Link Storage' }}
                    </button>
                  </div>
                  <p class="text-[9px] text-app-muted">Enables dynamic backup and real-time syncing of grid models across developer terminals.</p>
                </div>
              </div>
            }

          </div>
        </aside>
      </div>

      <!-- Bottom Results and Live log footer -->
      <footer 
        id="sld-south-pane"
        class="editor-themed-pane transition-all duration-300 ease-in-out bg-app-surface border-app-border text-app-text flex shrink-0 select-text overflow-hidden"
        [class.h-56]="!southCollapsed()"
        [class.h-0]="southCollapsed()"
        [class.border-t]="!southCollapsed()"
      >
        
        <!-- Live solver terminal logs -->
        <div class="w-72 border-r border-app-border p-4 flex flex-col overflow-hidden shrink-0">
          <div class="text-[10px] uppercase text-app-muted font-bold mb-2 tracking-wider">Solver Logs</div>
          <div #logContainer class="flex-1 overflow-y-auto font-mono text-[9px] space-y-1 pr-1 text-app-muted select-text scrollbar-thin">
            @if (gridState.simulationLogs().length === 0) {
              <p class="text-app-muted">[IDLE] Terminal waiting for simulator launch...</p>
            } @else {
              @for (log of gridState.simulationLogs(); track $index) {
                <p [ngClass]="getLogClass(log)">
                  {{ log }}
                </p>
              }
            }
          </div>
        </div>

        <!-- Simulation Tabular output and responsive visual chart -->
        <div class="flex-1 p-4 flex flex-col md:flex-row gap-6 overflow-hidden">
          
          <!-- Tabular Results values -->
          <div class="flex-1 overflow-y-auto">
            <div class="flex items-center justify-between mb-2">
              <div class="text-[10px] uppercase text-app-muted font-bold tracking-wider">Grid State Overview</div>
              @if (gridState.simulationResults()) {
                <div class="flex gap-4 text-[9px] font-mono text-[#4f98a3] font-bold">
                  <span>LOSSES: {{ gridState.simulationResults()?.losses_mw?.toFixed(2) }} MW</span>
                  <span>RESIDUAL: {{ gridState.simulationResults()?.residual?.toExponential(2) }}</span>
                </div>
              }
            </div>

            <table class="w-full text-left">
              <thead>
                <tr class="text-[9px] text-app-muted border-b border-app-border">
                  <th class="pb-1.5 font-medium uppercase">NODE</th>
                  <th class="pb-1.5 font-medium uppercase">VOLTS (KV)</th>
                  <th class="pb-1.5 font-medium uppercase text-center">V-PU</th>
                  <th class="pb-1.5 font-medium uppercase text-center">ANGLE (DEG)</th>
                  <th class="pb-1.5 font-medium uppercase text-center">STATUS</th>
                </tr>
              </thead>
              <tbody class="text-[10px] font-mono">
                @for (b of activeData().buses; track b.id) {
                  <tr class="border-b border-app-border hover:bg-app-surface-hover/40">
                    <td class="py-1.5 font-bold text-app-text-bright">{{ b.id }}</td>
                    <td class="py-1.5">{{ b.v_mag ? (b.v_mag * b.base_kv).toFixed(2) : b.base_kv.toFixed(2) }}</td>
                    <td [class]="'py-1.5 text-center ' + getVoltColor(b.v_mag)">
                      {{ b.v_mag ? b.v_mag.toFixed(3) : '1.000' }}
                    </td>
                    <td class="py-1.5 text-center text-app-muted">
                      {{ b.v_ang ? b.v_ang.toFixed(2) : '0.00' }}°
                    </td>
                    <td class="py-1.5 text-center">
                      <span [class]="'px-1.5 py-0.5 rounded text-[8px] font-bold ' + getStatusBadgeClass(b.v_mag)">
                        {{ getStatusText(b.v_mag) }}
                      </span>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>

          <!-- Dynamic Voltage Profile SVG chart -->
          <div class="w-64 border-l border-app-border pl-6 flex flex-col justify-between shrink-0 h-full overflow-hidden">
            <div class="text-[10px] uppercase text-app-muted font-bold tracking-wider mb-2">Voltage Profile (P.U.)</div>
            
            <div class="flex-1 bg-app-input-bg border border-app-border rounded-lg p-2.5 relative flex items-end justify-between h-28 overflow-hidden">
              <!-- Background reference limits grids -->
              <div class="absolute inset-x-0 top-1/6 border-t border-red-500/10 pointer-events-none" title="High limit (1.05 p.u.)"></div>
              <div class="absolute inset-x-0 bottom-1/6 border-t border-yellow-500/10 pointer-events-none" title="Low limit (0.95 p.u.)"></div>
              <div class="absolute inset-y-0 left-0 text-[8px] text-app-muted font-mono flex flex-col justify-between pl-1 h-full select-none">
                <span>1.05</span>
                <span>1.00</span>
                <span>0.95</span>
              </div>

              <!-- Real render bars for each bus -->
              @for (b of activeData().buses; track b.id) {
                <div class="flex-1 flex flex-col items-center gap-1 group z-10">
                  <span class="text-[8px] font-mono font-bold text-app-muted group-hover:text-app-text-bright transition-all">
                    {{ b.v_mag ? b.v_mag.toFixed(2) : '1.00' }}
                  </span>
                  
                  <!-- SVG styled Bar Container with fixed height so percentage height of child works -->
                  <div class="h-16 w-6 relative flex items-end justify-center">
                    <div 
                      [style.height]="getBarHeight(b.v_mag)"
                      [class]="'w-6 rounded-t transition-all ' + getBarColor(b.v_mag)"
                    ></div>
                  </div>

                  <span class="text-[8px] font-mono font-semibold text-[#4f98a3] uppercase mt-1 truncate max-w-10">
                    {{ b.id }}
                  </span>
                </div>
              }
            </div>
          </div>

        </div>
      </footer>
    </div>
  `,
  styles: [`
    .sld-workspace {
      --sld-canvas-bg: #0a0c0e;
      --sld-grid-dot: #1a2026;
      --sld-panel-bg: rgb(18 22 27 / 0.95);
      --sld-panel-border: rgb(79 152 163 / 0.22);
      --sld-panel-muted: #9ca3af;
      --sld-panel-strong: #f3f4f6;
      --sld-control-bg: #1f2937;
      --sld-control-hover: #4f98a3;
      --sld-label: #ffffff;
      --sld-equipment-fill: #12161b;
      --sld-equipment-edge: #071014;
      --sld-selection: #bff8ff;
      --sld-panel-shadow: 0 16px 30px rgb(0 0 0 / 0.34);
      background-color: var(--sld-canvas-bg);
      background-image: radial-gradient(var(--sld-grid-dot) 1px, transparent 1px);
      background-size: 24px 24px;
      transition: background-color 300ms ease, color 300ms ease;
    }

    .sld-workspace[data-sld-theme='light'] {
      --sld-canvas-bg: #f8fafc;
      --sld-grid-dot: #cbd5e1;
      --sld-panel-bg: rgb(255 255 255 / 0.96);
      --sld-panel-border: rgb(15 118 134 / 0.28);
      --sld-panel-muted: #475569;
      --sld-panel-strong: #0f172a;
      --sld-control-bg: #e2e8f0;
      --sld-control-hover: #7bc2cc;
      --sld-label: #0f172a;
      --sld-equipment-fill: #ffffff;
      --sld-equipment-edge: #334155;
      --sld-selection: #0e7490;
      --sld-panel-shadow: 0 16px 30px rgb(15 23 42 / 0.14);
    }

    .sld-floating-panel {
      background-color: var(--sld-panel-bg);
      border-color: var(--sld-panel-border);
      color: var(--sld-panel-muted);
      box-shadow: var(--sld-panel-shadow);
      transition: background-color 300ms ease, border-color 300ms ease, color 300ms ease;
    }

    .sld-strong {
      color: var(--sld-panel-strong);
    }

    .sld-divider {
      border-color: var(--sld-panel-border);
    }

    .sld-control,
    .sld-mode-button {
      background-color: var(--sld-control-bg);
      color: var(--sld-panel-muted);
      transition: background-color 160ms ease, color 160ms ease;
    }

    .sld-mode-button {
      background-color: transparent;
    }

    .sld-control:hover,
    .sld-mode-button:hover {
      background-color: var(--sld-control-hover);
      color: #071014;
    }

    .sld-pane-toggle:hover {
      background-color: var(--sld-control-bg);
      color: #0e7490;
    }

    .sld-labels-hidden text {
      display: none;
    }
  `]
})
export class EditorComponent {
  @ViewChild('canvasSvg') canvasSvg!: ElementRef<SVGElement>;

  authService = inject(AuthService);
  projectService = inject(ProjectService);
  gridState = inject(GridStateService);
  theme = inject(Theme);
  private router = inject(Router);

  // SLD Pan & Zoom States
  sldPanX = signal<number>(0);
  sldPanY = signal<number>(0);
  sldZoom = signal<number>(1.0);
  showSldLabels = signal<boolean>(true);
  isPanning = signal<boolean>(false);
  panStartX = 0;
  panStartY = 0;

  // States
  activeTool = signal<'pointer' | 'bus' | 'generator' | 'load' | 'line' | 'transformer'>('pointer');
  viewMode = signal<'sld' | 'map'>('sld');
  heatmapMode = signal<HeatmapMode>('off');
  readonly heatmapModes: readonly { value: HeatmapMode; label: string }[] = [
    { value: 'off', label: 'Off' },
    { value: 'voltage', label: 'Voltage' },
    { value: 'line', label: 'Line' },
    { value: 'transformer', label: 'Transformer' },
  ];
  selectedId = signal<string | null>(null);
  selectedType = signal<'bus' | 'generator' | 'load' | 'line' | 'transformer' | null>(null);
  activeTab = signal<'sim' | 'props' | 'settings'>('sim');
  eastCollapsed = signal<boolean>(false);
  southCollapsed = signal<boolean>(false);

  private currentBusResults = computed(() => new Map(
    (this.gridState.simulationResults()?.busResults ?? []).map(result => [result.id, result]),
  ));
  private currentLineResults = computed(() => new Map(
    (this.gridState.simulationResults()?.lineResults ?? []).map(result => [result.id, result]),
  ));
  private currentTransformerResults = computed(() => new Map(
    (this.gridState.simulationResults()?.transformerResults ?? []).map(result => [result.id, result]),
  ));

  heatmapAvailability = computed(() => ({
    voltage: Array.from(this.currentBusResults().values()).some(result => worstVoltageMetric(result) !== null),
    line: Array.from(this.currentLineResults().values()).some(result => finiteMetric(result.loading_percent) !== null),
    transformer: Array.from(this.currentTransformerResults().values()).some(result => finiteMetric(result.loading_percent) !== null),
  }));

  activeHeatmapScale = computed(() => {
    const mode = this.heatmapMode();
    return mode === 'off' ? null : HEATMAP_SCALES[mode];
  });

  activeHeatmapGradient = computed(() => {
    const mode = this.heatmapMode();
    return mode === 'off' ? '' : heatmapGradient(mode);
  });

  heatmapSummary = computed(() => {
    const mode = this.heatmapMode();
    const values = mode === 'voltage'
      ? Array.from(this.currentBusResults().values()).map(result => worstVoltageMetric(result))
      : mode === 'line'
        ? Array.from(this.currentLineResults().values()).map(result => result.loading_percent)
        : mode === 'transformer'
          ? Array.from(this.currentTransformerResults().values()).map(result => result.loading_percent)
          : [];
    const finiteValues = values
      .map(value => finiteMetric(value))
      .filter((value): value is number => value !== null);
    if (finiteValues.length === 0) return { count: 0, range: 'No data' };
    const decimals = mode === 'voltage' ? 3 : 1;
    const unit = mode === 'voltage' ? ' p.u.' : '%';
    return {
      count: finiteValues.length,
      range: `${Math.min(...finiteValues).toFixed(decimals)}–${Math.max(...finiteValues).toFixed(decimals)}${unit}`,
    };
  });

  toggleEast() {
    this.eastCollapsed.update(v => !v);
  }

  toggleSouth() {
    this.southCollapsed.update(v => !v);
  }

  toggleSldLabels() {
    this.showSldLabels.update(show => !show);
  }

  tolerance = '0.0001';
  maxIterations = 100;
  apiEndpoint = 'https://ece.electrisim.org/api/v1';
  googleDriveConnected = signal<boolean>(false);

  // Line drawing temp state
  drawingLineFrom = signal<string | null>(null);
  mouseX = signal<number>(0);
  mouseY = signal<number>(0);

  // Dragging bus state
  draggedBus = signal<Bus | null>(null);
  draggedBusId = signal<string | null>(null);
  draggedX = signal<number>(0);
  draggedY = signal<number>(0);
  dragOffsetX = 0;
  dragOffsetY = 0;

  // Ultra-high performance O(1) reactive lookup map for bus coordinates
  busCoordsMap = computed(() => {
    const map = new Map<string, { x: number; y: number }>();
    const buses = this.activeData().buses;
    buses.forEach(b => {
      map.set(b.id, { x: b.x, y: b.y });
    });
    // Overlay currently dragged coordinates instantly
    const draggedId = this.draggedBusId();
    if (draggedId) {
      map.set(draggedId, { x: this.draggedX(), y: this.draggedY() });
    }
    return map;
  });

  private sldLineTransform = computed(() => {
    const anchors = this.activeData().buses.filter((bus): bus is Bus & { lat: number; lng: number } =>
      Number.isFinite(bus.lat) &&
      Number.isFinite(bus.lng) &&
      Number.isFinite(bus.x) &&
      Number.isFinite(bus.y),
    );

    if (anchors.length < 2) return null;

    const xTransform = this.fitAxisTransform(
      anchors.map(bus => bus.lng),
      anchors.map(bus => bus.x),
    );
    const yTransform = this.fitAxisTransform(
      anchors.map(bus => bus.lat),
      anchors.map(bus => bus.y),
    );

    return xTransform && yTransform ? { x: xTransform, y: yTransform } : null;
  });

  sldLineRoutes = computed(() => {
    const routes = new Map<string, SldLineRoute>();
    const busCoords = this.busCoordsMap();
    const transform = this.sldLineTransform();

    for (const line of this.activeData().lines) {
      const from = busCoords.get(line.from_bus);
      const to = busCoords.get(line.to_bus);
      if (!from || !to) continue;

      let points: SldPoint[] | null = null;
      if (transform && Array.isArray(line.coordinates) && line.coordinates.length >= 2) {
        const validCoordinates = line.coordinates.every(coordinate =>
          Number.isFinite(coordinate?.lat) && Number.isFinite(coordinate?.lng),
        );

        if (validCoordinates) {
          points = line.coordinates.map(coordinate => ({
            x: transform.x.scale * coordinate.lng + transform.x.offset,
            y: transform.y.scale * coordinate.lat + transform.y.offset,
          }));

          if (!points.every(point => Number.isFinite(point.x) && Number.isFinite(point.y))) {
            points = null;
          }

          if (points) {
            const forwardError = this.pointDistance(points[0], from) +
              this.pointDistance(points[points.length - 1], to);
            const reverseError = this.pointDistance(points[0], to) +
              this.pointDistance(points[points.length - 1], from);
            if (reverseError < forwardError) points.reverse();

            // Keep stored routes attached to live bus positions without distorting bends.
            points[0] = { ...from };
            points[points.length - 1] = { ...to };
          }
        }
      }

      routes.set(line.id, this.createSldLineRoute(points ?? [{ ...from }, { ...to }], points !== null));
    }

    return routes;
  });

  sldLineGeometryStats = computed(() => ({
    routed: Array.from(this.sldLineRoutes().values()).filter(route => route.routed).length,
    total: this.activeData().lines.length,
  }));

  useSphericalBusSymbols = computed(() => this.activeData().buses.length > 50);

  private busById = computed(() => {
    const map = new Map<string, Bus>();
    for (const bus of this.activeData().buses) {
      map.set(bus.id, bus);
    }
    return map;
  });

  private voltageThicknessDomain = computed(() => createVoltageThicknessDomain(
    this.activeData().buses.map(bus => bus.base_kv),
  ));

  voltageClasses = computed(() => {
    const classes = Array.from(new Set(
      this.activeData().buses
        .map(bus => bus.base_kv)
        .filter(baseKv => Number.isFinite(baseKv) && baseKv > 0),
    )).sort((left, right) => left - right);

    return classes.map((kv, index) => {
      const value = this.formatVoltageClassValue(kv);
      return {
        kv,
        value,
        label: `${value} kV`,
        color: this.getVoltageClassColorByIndex(index),
      };
    });
  });

  private voltageColorByKv = computed(() => new Map(
    this.voltageClasses().map(voltageClass => [voltageClass.kv, voltageClass.color]),
  ));

  private threePhaseDistributionGrid = computed(() => {
    const project = this.gridState.activeProject();
    const buses = this.activeData().buses;
    if (!project || buses.length === 0) return false;

    const normalizedProjectId = project.id.toLowerCase();
    const identity = `${normalizedProjectId} ${project.name}`.toLowerCase();
    const hasKnownThreePhaseIdentity = normalizedProjectId === 'ieee_dataport_meshed' || [
      'p3',
      'threephase',
      '3phase',
      'ieee123',
      'ieee9500',
    ].some(marker => identity.includes(marker));
    const hasCompletePhaseTelemetry = buses.some(bus =>
      bus.vm_a !== undefined && bus.vm_b !== undefined && bus.vm_c !== undefined,
    );
    const distributionBusCount = buses.filter(bus =>
      Number.isFinite(bus.base_kv) && bus.base_kv > 0 && bus.base_kv <= 35,
    ).length;
    const hasDistributionEvidence = distributionBusCount >= Math.ceil(buses.length / 2);

    return (hasKnownThreePhaseIdentity || hasCompletePhaseTelemetry) && hasDistributionEvidence;
  });

  // Strongly typed selectors for properties form bindings
  selectedBus = computed<Bus | null>(() => {
    const id = this.selectedId();
    if (id && this.selectedType() === 'bus') {
      return this.activeData().buses.find(b => b.id === id) || null;
    }
    return null;
  });

  selectedGenerator = computed<Generator | null>(() => {
    const id = this.selectedId();
    if (id && this.selectedType() === 'generator') {
      return this.activeData().generators.find(g => g.id === id) || null;
    }
    return null;
  });

  selectedLoad = computed<Load | null>(() => {
    const id = this.selectedId();
    if (id && this.selectedType() === 'load') {
      return this.activeData().loads.find(l => l.id === id) || null;
    }
    return null;
  });

  selectedLine = computed<Line | null>(() => {
    const id = this.selectedId();
    if (id && this.selectedType() === 'line') {
      return this.activeData().lines.find(l => l.id === id) || null;
    }
    return null;
  });

  selectedTransformer = computed<Transformer | null>(() => {
    const id = this.selectedId();
    if (id && this.selectedType() === 'transformer') {
      return this.activeData().transformers.find(t => t.id === id) || null;
    }
    return null;
  });

  constructor() {
    if (!this.authService.isAuthenticated()) {
      this.router.navigate(['/login']);
    }

    // Scroll to bottom of logs on update
    effect(() => {
      this.gridState.simulationLogs();
      setTimeout(() => {
        const c = document.querySelector('.scrollbar-thin');
        if (c) c.scrollTop = c.scrollHeight;
      }, 50);
    });

    effect(() => {
      const activeProjectId = this.gridState.activeProject()?.id;
      const hasResults = this.gridState.simulationResults() !== null;
      const mode = this.heatmapMode();
      if (!activeProjectId || !hasResults || (mode !== 'off' && !this.isHeatmapModeAvailable(mode))) {
        this.heatmapMode.set('off');
      }
    });
  }

  activeData() {
    return this.gridState.topology();
  }

  setHeatmapMode(mode: HeatmapMode): void {
    if (this.isHeatmapModeAvailable(mode)) {
      this.heatmapMode.set(mode);
    }
  }

  isHeatmapModeAvailable(mode: HeatmapMode): boolean {
    if (mode === 'off') return true;
    return this.heatmapAvailability()[mode];
  }

  heatmapModeTitle(mode: HeatmapMode): string {
    if (mode === 'off') return 'Disable result heatmap';
    if (this.isHeatmapModeAvailable(mode)) return `Show ${HEATMAP_SCALES[mode].title.toLowerCase()}`;
    if (mode === 'voltage') return 'No solved bus voltage data';
    if (mode === 'line') return 'No solved line loading data';
    return 'No solved transformer loading data';
  }

  heatmapButtonClass(mode: HeatmapMode): string {
    const base = 'rounded px-2 py-1 text-[8px] font-bold uppercase tracking-wider font-mono transition-colors ';
    if (!this.isHeatmapModeAvailable(mode)) {
      return `${base}sld-mode-button cursor-not-allowed opacity-55`;
    }
    if (this.heatmapMode() === mode) {
      return `${base}cursor-pointer bg-[#7BC2CC] text-[#071014] shadow-[0_0_8px_rgba(123,194,204,0.35)]`;
    }
    return `${base}sld-mode-button cursor-pointer focus-visible:outline focus-visible:outline-1 focus-visible:outline-[#7BC2CC]`;
  }

  getBusHeatmapValue(bus: Bus): number | null {
    return worstVoltageMetric(this.currentBusResults().get(bus.id));
  }

  getLineHeatmapValue(line: Line): number | null {
    return finiteMetric(this.currentLineResults().get(line.id)?.loading_percent);
  }

  getTransformerHeatmapValue(transformer: Transformer): number | null {
    return finiteMetric(this.currentTransformerResults().get(transformer.id)?.loading_percent);
  }

  getHeatmapOpacity(asset: 'bus' | 'line' | 'transformer', value: number | null | undefined): number {
    const mode = this.heatmapMode();
    if (mode === 'off') return 1;
    const isTarget = (mode === 'voltage' && asset === 'bus') || mode === asset;
    if (!isTarget) return 0.24;
    return finiteMetric(value) === null ? 0.28 : 1;
  }

  getHeatmapLabelOpacity(asset: 'bus' | 'line' | 'transformer'): number {
    const mode = this.heatmapMode();
    if (mode === 'off') return 1;
    const isTarget = (mode === 'voltage' && asset === 'bus') || mode === asset;
    return isTarget ? 1 : 0.28;
  }

  getPeripheralTelemetryOpacity(id: string): number {
    const mode = this.heatmapMode();
    if (mode !== 'voltage' && mode !== 'line') return 1;
    return this.selectedId() === id ? 1 : 0.28;
  }

  getVoltageAnnotationOpacity(): number {
    const mode = this.heatmapMode();
    return mode === 'voltage' || mode === 'line' ? 0.55 : 1;
  }

  isThreePhaseGrid(): boolean {
    const p = this.gridState.activeProject();
    if (!p) return false;
    return p.id.toLowerCase().includes('p3') || 
           p.id.toLowerCase().includes('threephase') ||
           p.id.toLowerCase().includes('3phase') ||
           p.id.toLowerCase().includes('ieee123') ||
           p.id.toLowerCase().includes('ieee9500') ||
           p.data.buses.some(b => b.vm_a !== undefined);
  }

  isThreePhaseDistributionGrid(): boolean {
    return this.threePhaseDistributionGrid();
  }

  getBusVoltageClass(bus: Bus): string | null {
    return Number.isFinite(bus.base_kv) && bus.base_kv > 0
      ? this.formatVoltageClassValue(bus.base_kv)
      : null;
  }

  getBusNominalKv(bus: Bus): number | null {
    return Number.isFinite(bus.base_kv) && bus.base_kv > 0 ? bus.base_kv : null;
  }

  getBusVoltageScale(bus: Bus): number {
    return voltageThicknessScale(this.getBusNominalKv(bus), this.voltageThicknessDomain());
  }

  getLineVoltageScale(line: Line): number {
    return voltageThicknessScale(this.getLineBaseKv(line), this.voltageThicknessDomain());
  }

  getSldLineWidth(line: Line): number {
    return 2 * this.getLineVoltageScale(line);
  }

  getSldBusSphereRadius(bus: Bus): number {
    return 5.5 * this.getBusVoltageScale(bus);
  }

  getSldBusBarHeight(bus: Bus): number {
    return 4 * this.getBusVoltageScale(bus);
  }

  getLineVoltageClass(line: Line): string | null {
    const baseKv = this.getLineBaseKv(line);
    return baseKv === null ? null : this.formatVoltageClassValue(baseKv);
  }

  getBusFill(bus: Bus): string {
    if (this.heatmapMode() === 'voltage') {
      const value = this.getBusHeatmapValue(bus);
      return value === null ? '#334047' : heatmapColor('voltage', value);
    }
    if (this.isThreePhaseDistributionGrid()) {
      return this.voltageColorByKv().get(bus.base_kv) ?? '#E0E0E0';
    }
    return this.selectedId() === bus.id ? '#4f98a3' : '#E0E0E0';
  }

  getLineStroke(line: Line): string {
    if (this.heatmapMode() === 'line') {
      const value = this.getLineHeatmapValue(line);
      return value === null ? '#334047' : heatmapColor('line', value);
    }
    if (this.isThreePhaseDistributionGrid()) {
      const baseKv = this.getLineBaseKv(line);
      return baseKv === null
        ? '#325055'
        : (this.voltageColorByKv().get(baseKv) ?? '#325055');
    }
    return this.selectedId() === line.id ? '#4f98a3' : '#325055';
  }

  getTransformerStroke(transformer: Transformer): string {
    if (this.heatmapMode() === 'transformer') {
      const value = this.getTransformerHeatmapValue(transformer);
      return value === null ? '#334047' : heatmapColor('transformer', value);
    }
    return '#2a727c';
  }

  getLineBaseKv(line: Line): number | null {
    const buses = this.busById();
    const fromBaseKv = buses.get(line.from_bus)?.base_kv;
    if (fromBaseKv !== undefined && Number.isFinite(fromBaseKv) && fromBaseKv > 0) {
      return fromBaseKv;
    }

    const toBaseKv = buses.get(line.to_bus)?.base_kv;
    return toBaseKv !== undefined && Number.isFinite(toBaseKv) && toBaseKv > 0
      ? toBaseKv
      : null;
  }

  private formatVoltageClassValue(baseKv: number): string {
    return Number.parseFloat(baseKv.toPrecision(8)).toString();
  }

  private getVoltageClassColorByIndex(index: number): string {
    if (index < VOLTAGE_CLASS_COLORS.length) {
      return VOLTAGE_CLASS_COLORS[index];
    }

    const hue = Math.round((index * 137.508 + 25) % 360);
    return `hsl(${hue} 78% 65%)`;
  }

  setTool(tool: 'pointer' | 'bus' | 'generator' | 'load' | 'line' | 'transformer') {
    this.activeTool.set(tool);
    this.drawingLineFrom.set(null);
    this.selectedId.set(null);
    this.selectedType.set(null);
  }

  getToolClass(tool: string) {
    const base = "p-2.5 rounded-lg transition-all cursor-pointer ";
    if (this.activeTool() === tool) {
      return base + "text-[#0A0C0E] bg-[#4f98a3] shadow-[0_0_12px_rgba(79,152,163,0.4)]";
    }
    return base + "text-app-muted hover:text-app-text-bright hover:bg-app-surface-hover";
  }

  getBusCoords(busId: string): { x: number; y: number } | null {
    return this.busCoordsMap().get(busId) || null;
  }

  getDistance(p1: { x: number; y: number }, p2: { x: number; y: number }): number {
    return Math.sqrt(Math.pow(p2.x - p1.x, 2) + Math.pow(p2.y - p1.y, 2));
  }

  private fitAxisTransform(rawValues: number[], canvasValues: number[]): AxisTransform | null {
    const count = rawValues.length;
    if (count < 2 || count !== canvasValues.length) return null;

    const rawMin = Math.min(...rawValues);
    const rawMax = Math.max(...rawValues);
    const canvasMin = Math.min(...canvasValues);
    const canvasMax = Math.max(...canvasValues);
    const rawSpan = rawMax - rawMin;
    const canvasSpan = canvasMax - canvasMin;
    if (!Number.isFinite(rawSpan) || !Number.isFinite(canvasSpan) || rawSpan <= 1e-9 || canvasSpan <= 1e-9) {
      return null;
    }

    const rawMean = rawValues.reduce((sum, value) => sum + value, 0) / count;
    const canvasMean = canvasValues.reduce((sum, value) => sum + value, 0) / count;
    let covariance = 0;
    let variance = 0;
    for (let index = 0; index < count; index += 1) {
      const rawDelta = rawValues[index] - rawMean;
      covariance += rawDelta * (canvasValues[index] - canvasMean);
      variance += rawDelta * rawDelta;
    }

    if (!Number.isFinite(variance) || variance <= 1e-12) return null;
    const scale = covariance / variance;
    const offset = canvasMean - scale * rawMean;
    if (!Number.isFinite(scale) || !Number.isFinite(offset) || Math.abs(scale) <= 1e-12) return null;

    const squaredResidual = rawValues.reduce((sum, rawValue, index) => {
      const residual = canvasValues[index] - (scale * rawValue + offset);
      return sum + residual * residual;
    }, 0);
    const normalizedRmse = Math.sqrt(squaredResidual / count) / canvasSpan;
    if (!Number.isFinite(normalizedRmse) || normalizedRmse > 0.12) return null;

    return { scale, offset };
  }

  private pointDistance(left: SldPoint, right: SldPoint): number {
    return Math.hypot(right.x - left.x, right.y - left.y);
  }

  private createSldLineRoute(points: SldPoint[], routed: boolean): SldLineRoute {
    const segments = points.slice(1).map((point, index) => {
      const start = points[index];
      return {
        start,
        end: point,
        length: this.pointDistance(start, point),
      };
    });
    const totalLength = segments.reduce((sum, segment) => sum + segment.length, 0);

    let midpoint = { ...points[0] };
    let tangent = { x: 0, y: 0 };
    if (totalLength > 0) {
      const halfway = totalLength / 2;
      let traversed = 0;
      const middleSegment = segments.find(segment => {
        if (traversed + segment.length >= halfway) return true;
        traversed += segment.length;
        return false;
      }) ?? segments[segments.length - 1];
      const localDistance = halfway - traversed;
      const ratio = middleSegment.length > 0 ? localDistance / middleSegment.length : 0;
      midpoint = {
        x: middleSegment.start.x + (middleSegment.end.x - middleSegment.start.x) * ratio,
        y: middleSegment.start.y + (middleSegment.end.y - middleSegment.start.y) * ratio,
      };
      tangent = {
        x: middleSegment.end.x - middleSegment.start.x,
        y: middleSegment.end.y - middleSegment.start.y,
      };
    }

    return {
      points,
      pointString: points.map(point => `${this.formatSldCoordinate(point.x)},${this.formatSldCoordinate(point.y)}`).join(' '),
      midpoint,
      tangent,
      routed,
    };
  }

  private formatSldCoordinate(value: number): string {
    return Number.parseFloat(value.toFixed(4)).toString();
  }

  getArrowPoints(midX: number, midY: number, dirX: number, dirY: number): string {
    const len = Math.sqrt(dirX * dirX + dirY * dirY);
    if (len === 0) return '';
    const uX = dirX / len;
    const uY = dirY / len;
    const arrowSize = 6;
    // Tip of arrow
    const tipX = midX + uX * arrowSize;
    const tipY = midY + uY * arrowSize;
    // Left flap
    const leftX = midX - uX * arrowSize - uY * (arrowSize / 1.5);
    const leftY = midY - uY * arrowSize + uX * (arrowSize / 1.5);
    // Right flap
    const rightX = midX - uX * arrowSize + uY * (arrowSize / 1.5);
    const rightY = midY - uY * arrowSize - uX * (arrowSize / 1.5);

    return `${tipX},${tipY} ${leftX},${leftY} ${rightX},${rightY}`;
  }

  // Handle bus clicks & drags with modern Pointer Capture
  onBusMouseDown(event: MouseEvent | PointerEvent, bus: Bus) {
    if (this.activeTool() !== 'pointer') return;
    event.stopPropagation();

    // Acquire pointer capture on the clicked element to track dragging reliably even if mouse leaves bounds!
    try {
      const target = event.target as HTMLElement;
      if (target && typeof target.setPointerCapture === 'function' && event instanceof PointerEvent) {
        target.setPointerCapture(event.pointerId);
      }
    } catch {
      // Skipped
    }

    this.draggedBus.set(bus);
    this.draggedBusId.set(bus.id);
    this.draggedX.set(bus.x);
    this.draggedY.set(bus.y);
    
    // Get mouse coordinate in grid space
    const rect = this.canvasSvg.nativeElement.getBoundingClientRect();
    const mouseGridX = (event.clientX - rect.left - this.sldPanX()) / this.sldZoom();
    const mouseGridY = (event.clientY - rect.top - this.sldPanY()) / this.sldZoom();
    
    this.dragOffsetX = mouseGridX - bus.x;
    this.dragOffsetY = mouseGridY - bus.y;
  }

  onCanvasMouseDown(event: MouseEvent | PointerEvent) {
    // If middle mouse, right mouse, or clicking the empty canvas when pointer tool is active
    if (event.button === 1 || event.button === 2 || (this.activeTool() === 'pointer' && event.target === event.currentTarget)) {
      this.isPanning.set(true);
      this.panStartX = event.clientX - this.sldPanX();
      this.panStartY = event.clientY - this.sldPanY();
      
      if (event.button === 2) {
        event.preventDefault();
      }
    }
  }

  onCanvasMouseMove(event: MouseEvent | PointerEvent) {
    const rect = this.canvasSvg.nativeElement.getBoundingClientRect();
    const screenX = event.clientX - rect.left;
    const screenY = event.clientY - rect.top;
    
    // Convert to grid space
    const gridX = Math.round((screenX - this.sldPanX()) / this.sldZoom());
    const gridY = Math.round((screenY - this.sldPanY()) / this.sldZoom());

    this.mouseX.set(gridX);
    this.mouseY.set(gridY);

    if (this.isPanning()) {
      this.sldPanX.set(event.clientX - this.panStartX);
      this.sldPanY.set(event.clientY - this.panStartY);
      return;
    }

    // Relocate dragged Bus
    const dragged = this.draggedBus();
    if (dragged) {
      const newX = Math.round(gridX - this.dragOffsetX);
      const newY = Math.round(gridY - this.dragOffsetY);
      this.draggedX.set(newX);
      this.draggedY.set(newY);
    }
  }

  onCanvasMouseUp(event?: MouseEvent | PointerEvent) {
    if (event) {
      // Safely release pointer capture
      try {
        const target = event.target as HTMLElement;
        if (target && typeof target.releasePointerCapture === 'function' && event instanceof PointerEvent) {
          target.releasePointerCapture(event.pointerId);
        }
      } catch {
        // Ignored
      }
    }

    if (this.isPanning()) {
      this.isPanning.set(false);
    }
    const dragged = this.draggedBus();
    if (dragged) {
      const finalX = this.draggedX();
      const finalY = this.draggedY();

      this.draggedBus.set(null);
      this.draggedBusId.set(null);

      const parent = this.gridState.activeProject();
      if (parent) {
        const updatedBuses = parent.data.buses.map(b => {
          if (b.id === dragged.id) {
            return {
              ...b,
              x: finalX,
              y: finalY
            };
          }
          return b;
        });
        this.projectService.updateProjectData({
          ...parent.data,
          buses: updatedBuses
        });
      }
    }
  }

  onCanvasMouseLeave() {
    if (this.isPanning()) {
      this.isPanning.set(false);
    }
    if (this.draggedBus()) {
      this.onCanvasMouseUp();
    }
  }

  onCanvasWheel(event: WheelEvent) {
    const zoomFactor = 1.1;
    const direction = event.deltaY < 0 ? 1 : -1;
    
    const rect = this.canvasSvg.nativeElement.getBoundingClientRect();
    const mouseX = event.clientX - rect.left;
    const mouseY = event.clientY - rect.top;

    const oldZoom = this.sldZoom();
    let newZoom = direction > 0 ? oldZoom * zoomFactor : oldZoom / zoomFactor;
    
    // Limit zoom level
    newZoom = Math.min(5, Math.max(0.2, newZoom));

    const px = mouseX - (mouseX - this.sldPanX()) * (newZoom / oldZoom);
    const py = mouseY - (mouseY - this.sldPanY()) * (newZoom / oldZoom);

    this.sldZoom.set(newZoom);
    this.sldPanX.set(px);
    this.sldPanY.set(py);
  }

  zoomSld(factor: number) {
    const oldZoom = this.sldZoom();
    let newZoom = oldZoom * factor;
    newZoom = Math.min(5, Math.max(0.2, newZoom));
    
    if (this.canvasSvg) {
      const rect = this.canvasSvg.nativeElement.getBoundingClientRect();
      const centerX = rect.width / 2;
      const centerY = rect.height / 2;
      
      const px = centerX - (centerX - this.sldPanX()) * (newZoom / oldZoom);
      const py = centerY - (centerY - this.sldPanY()) * (newZoom / oldZoom);
      
      this.sldZoom.set(newZoom);
      this.sldPanX.set(px);
      this.sldPanY.set(py);
    } else {
      this.sldZoom.set(newZoom);
    }
  }

  resetSldView() {
    this.sldZoom.set(1.0);
    this.sldPanX.set(0);
    this.sldPanY.set(0);
  }

  onCanvasKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      this.setTool('pointer');
    }
  }

  onCanvasClick(event: MouseEvent) {
    const rect = this.canvasSvg.nativeElement.getBoundingClientRect();
    const x = Math.round((event.clientX - rect.left - this.sldPanX()) / this.sldZoom());
    const y = Math.round((event.clientY - rect.top - this.sldPanY()) / this.sldZoom());

    const active = this.activeTool();
    const parent = this.gridState.activeProject();
    if (!parent) return;

    if (active === 'bus') {
      // Create a new Bus Bar
      const nextId = 'BUS_' + (parent.data.buses.length + 1);
      const newBus: Bus = {
        id: nextId,
        name: `Substation ${nextId}`,
        x,
        y,
        base_kv: 115,
        type: 'pq'
      };

      const updated = {
        ...parent.data,
        buses: [...parent.data.buses, newBus]
      };
      this.projectService.updateProjectData(updated);
      this.selectElement(event, 'bus', nextId);
      this.setTool('pointer');
    }
  }

  selectElement(event: Event, type: 'bus' | 'generator' | 'load' | 'line' | 'transformer', id: string) {
    event.stopPropagation();
    
    const active = this.activeTool();
    if (active === 'pointer') {
      this.selectedId.set(id);
      this.selectedType.set(type);
      this.activeTab.set('props');
    } else if (type === 'bus') {
      const parent = this.gridState.activeProject();
      if (!parent) return;

      if (active === 'generator') {
        // Connect Generator to Bus
        const nextId = 'GEN_' + (parent.data.generators.length + 1);
        const newGen: Generator = {
          id: nextId,
          bus_id: id,
          name: `Gen ${nextId}`,
          p_mw: 50,
          q_mvar: 15,
          v_set_pu: 1.02
        };
        this.projectService.updateProjectData({
          ...parent.data,
          generators: [...parent.data.generators, newGen]
        });
        this.setTool('pointer');
        this.selectElement(event, 'generator', nextId);
      } else if (active === 'load') {
        // Connect Load to Bus
        const nextId = 'LOAD_' + (parent.data.loads.length + 1);
        const newLoad: Load = {
          id: nextId,
          bus_id: id,
          name: `Load ${nextId}`,
          p_mw: 40,
          q_mvar: 12
        };
        this.projectService.updateProjectData({
          ...parent.data,
          loads: [...parent.data.loads, newLoad]
        });
        this.setTool('pointer');
        this.selectElement(event, 'load', nextId);
      } else if (active === 'line') {
        if (!this.drawingLineFrom()) {
          // Select starting Bus
          this.drawingLineFrom.set(id);
        } else {
          // Select ending Bus & commit connection
          const from = this.drawingLineFrom()!;
          if (from !== id) {
            const nextId = 'LINE_' + (parent.data.lines.length + 1);
            const newLine: Line = {
              id: nextId,
              from_bus: from,
              to_bus: id,
              name: `Transmission Line ${nextId}`,
              r_pu: 0.02,
              x_pu: 0.06,
              length_km: 15
            };
            this.projectService.updateProjectData({
              ...parent.data,
              lines: [...parent.data.lines, newLine]
            });
          }
          this.setTool('pointer');
        }
      } else if (active === 'transformer') {
        if (!this.drawingLineFrom()) {
          this.drawingLineFrom.set(id);
        } else {
          const from = this.drawingLineFrom()!;
          if (from !== id) {
            const nextId = 'XFRM_' + (parent.data.transformers.length + 1);
            const newTf: Transformer = {
              id: nextId,
              from_bus: from,
              to_bus: id,
              name: `Transformer ${nextId}`,
              r_pu: 0.01,
              x_pu: 0.08,
              tap: 1.0
            };
            this.projectService.updateProjectData({
              ...parent.data,
              transformers: [...parent.data.transformers, newTf]
            });
          }
          this.setTool('pointer');
        }
      }
    }
  }

  selectedElementData() {
    const id = this.selectedId();
    const type = this.selectedType();
    const data = this.activeData();

    if (!id || !type) return null;

    if (type === 'bus') return data.buses.find(b => b.id === id);
    if (type === 'generator') return data.generators.find(g => g.id === id);
    if (type === 'load') return data.loads.find(l => l.id === id);
    if (type === 'line') return data.lines.find(l => l.id === id);
    if (type === 'transformer') return data.transformers.find(t => t.id === id);

    return null;
  }

  onPropChange() {
    const parent = this.gridState.activeProject();
    if (parent) {
      this.projectService.updateProjectData({ ...parent.data });
    }
  }

  deleteElement(type: string, id: string) {
    const parent = this.gridState.activeProject();
    if (!parent) return;

    let { buses, generators, loads, lines, transformers } = parent.data;

    if (type === 'bus') {
      buses = buses.filter(b => b.id !== id);
      // Orphan clean up
      generators = generators.filter(g => g.bus_id !== id);
      loads = loads.filter(l => l.bus_id !== id);
      lines = lines.filter(l => l.from_bus !== id && l.to_bus !== id);
      transformers = transformers.filter(t => t.from_bus !== id && t.to_bus !== id);
    } else if (type === 'generator') {
      generators = generators.filter(g => g.id !== id);
    } else if (type === 'load') {
      loads = loads.filter(l => l.id !== id);
    } else if (type === 'line') {
      lines = lines.filter(l => l.id !== id);
    } else if (type === 'transformer') {
      transformers = transformers.filter(t => t.id !== id);
    }

    this.projectService.updateProjectData({
      buses, generators, loads, lines, transformers
    });

    this.selectedId.set(null);
    this.selectedType.set(null);
    this.activeTab.set('sim');
  }

  async saveProject() {
    await this.projectService.saveActiveProject();
  }

  runSolver(type: 'powerflow' | 'opf' | 'short-circuit' | 'contingency' | 'threephase-powerflow') {
    this.projectService.runAnalysis(type, {
      tolerance: parseFloat(this.tolerance),
      max_iterations: this.maxIterations
    });
  }

  toggleGoogleDrive() {
    this.googleDriveConnected.update(v => !v);
  }

  // UI Helpers
  getVoltColor(v: number | undefined): string {
    if (v === undefined) return 'text-gray-400';
    if (v < 0.95) return 'text-yellow-500 font-bold';
    if (v > 1.05) return 'text-red-500 font-bold';
    return 'text-[#22dae3]';
  }

  getStatusBadgeClass(v: number | undefined): string {
    if (v === undefined) return 'bg-gray-800 text-gray-400';
    if (v < 0.95) return 'bg-yellow-500/10 text-yellow-500 border border-yellow-500/30';
    if (v > 1.05) return 'bg-red-500/10 text-red-500 border border-red-500/30';
    return 'bg-green-500/10 text-green-500 border border-green-500/30';
  }

  getStatusText(v: number | undefined): string {
    if (v === undefined) return 'UNSOLVED';
    if (v < 0.95) return 'VOLT_LOW';
    if (v > 1.05) return 'VOLT_HIGH';
    return 'NOMINAL';
  }

  getLogClass(log: string): string {
    if (log.includes('[ERROR]')) return 'text-red-400';
    if (log.includes('[WARN]')) return 'text-yellow-500';
    if (log.includes('[TASK]')) return 'text-blue-400';
    if (log.includes('[INFO]')) return 'text-[#4f98a3]';
    return 'text-gray-400';
  }

  getBarHeight(v: number | undefined): string {
    const val = v || 1.0;
    // Map 0.90 to 1.10 p.u. to percentage heights (e.g. 20px to 100px)
    const minPu = 0.90;
    const maxPu = 1.10;
    const clamped = Math.max(minPu, Math.min(maxPu, val));
    const percent = ((clamped - minPu) / (maxPu - minPu)) * 100;
    return `${Math.round(percent)}%`;
  }

  getBarColor(v: number | undefined): string {
    if (v === undefined) return 'bg-gray-700';
    if (v < 0.95) return 'bg-yellow-500 shadow-[0_-3px_10px_rgba(234,179,8,0.3)]';
    if (v > 1.05) return 'bg-red-500 shadow-[0_-3px_10px_rgba(239,68,68,0.3)]';
    return 'bg-[#4f98a3] shadow-[0_-3px_10px_rgba(79,152,163,0.3)]';
  }
}
