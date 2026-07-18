import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule, Router } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import { ProjectService } from '../../services/project.service';
import { AuthService } from '../../services/auth.service';
import { Theme } from '../../services/theme';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [CommonModule, RouterModule, MatIconModule],
  template: `
    <div class="min-h-screen bg-app-bg text-app-text font-sans flex flex-col transition-colors duration-300">
      
      <!-- Top Navigation Header -->
      <header class="h-14 flex items-center justify-between px-6 border-b border-app-border bg-app-surface/80 backdrop-blur-md">
        <div class="flex items-center gap-4">
          <div class="w-8 h-8 bg-[#4f98a3] rounded flex items-center justify-center">
            <svg class="w-5 h-5 text-gray-950" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 10V3L4 14h7v7l9-11h-7z"/>
            </svg>
          </div>
          <div>
            <h1 class="text-sm font-bold tracking-tight text-app-text-bright uppercase">
              Power System Suite <span class="text-[#4f98a3] ml-2 font-mono">v1.0.4-stable</span>
            </h1>
            <p class="text-[9px] text-app-muted uppercase tracking-widest">Dashboard</p>
          </div>
        </div>

        <div class="flex items-center gap-6">
          <div class="hidden sm:flex gap-2">
            <div class="px-3 py-1 bg-[#4f98a3]/10 border border-[#4f98a3]/30 rounded text-[10px] text-[#4f98a3] font-mono font-medium">SYS_CPU: 14%</div>
            <div class="px-3 py-1 bg-[#4f98a3]/10 border border-[#4f98a3]/30 rounded text-[10px] text-[#4f98a3] font-mono font-medium">SYS_MEM: 1.2GB</div>
          </div>
          
          <div class="flex items-center gap-3 border-l border-app-border pl-4">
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

            <div class="text-right">
              <p class="text-xs text-app-text-bright font-medium">{{ authService.user()?.name || 'Engineer' }}</p>
              <p class="text-[9px] text-[#4f98a3] uppercase tracking-widest">{{ authService.user()?.role || 'Dispatcher' }}</p>
            </div>
            <a
              routerLink="/help/overview"
              class="px-2.5 py-1.5 bg-app-surface-hover border border-app-border rounded-lg text-[10px] uppercase font-bold tracking-widest hover:text-[#4f98a3] transition-all"
            >
              Help
            </a>

            <button 
              (click)="authService.logout()" 
              class="p-2 hover:bg-red-500/10 text-app-muted hover:text-red-400 rounded-lg transition-all cursor-pointer"
              title="Logout session"
            >
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h7a3 3 0 013 3v1"/>
              </svg>
            </button>
          </div>
        </div>
      </header>

      <!-- Main Terminal Dashboard -->
      <main class="flex-1 max-w-7xl w-full mx-auto p-6 md:p-8 space-y-8">
        
        <!-- Welcome Hero Banner with Glassmorphism -->
        <header class="bg-gradient-to-r from-app-surface/95 to-[#4f98a3]/5 border border-app-border rounded-2xl p-6 md:p-8 relative overflow-hidden flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div class="relative z-10 space-y-2">
            <span class="text-[9px] text-[#4f98a3] border border-app-border px-2.5 py-1 rounded bg-[#4f98a3]/5 font-mono uppercase font-bold tracking-widest">
              Secure Link Active
            </span>
            <h2 class="text-2xl font-bold text-app-text-bright uppercase tracking-tight">
              Welcome back
            </h2>
            <p class="text-xs text-app-muted max-w-xl leading-relaxed">
              Power System Suite compute node initialized. Select an active transmission network grid below to edit system impedances, run power flows, or manage N-1 operating envelopes.
            </p>
          </div>

          <button 
            (click)="showCreateModal.set(true)"
            class="px-5 py-3 bg-[#4f98a3] hover:bg-app-accent-hover text-gray-950 font-bold text-xs uppercase tracking-widest rounded-xl flex items-center justify-center gap-2 shadow-[0_0_20px_rgba(79,152,163,0.3)] transition-all cursor-pointer z-10 self-start md:self-center"
          >
            <svg class="w-4.5 h-4.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="3" d="M12 4v16m8-8H4"/>
            </svg>
            Create Grid Workspace
          </button>
        </header>

        <!-- System Telemetry Bento Row -->
        <section class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div class="bg-app-surface/80 border border-app-border p-4 rounded-xl flex items-center justify-between">
            <div>
              <p class="text-[9px] text-app-muted uppercase tracking-widest font-semibold">COGNITIVE SOLVER</p>
              <p class="text-2xl font-bold text-app-text-bright mt-1 font-mono">Gauss-Seidel</p>
            </div>
            <div class="w-10 h-10 bg-app-input-bg border border-app-border rounded-lg flex items-center justify-center text-[#4f98a3]">
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9.663 17h4.673M12 3v1m6.364.364l-.707.707M21 12h-1M4 12H3m3.343-5.657l.707-.707m2.828 9.9a5 5 0 113.536 0V21h-2v-5.343z"/>
              </svg>
            </div>
          </div>

          <div class="bg-app-surface/80 border border-app-border p-4 rounded-xl flex items-center justify-between">
            <div>
              <p class="text-[9px] text-app-muted uppercase tracking-widest font-semibold">SOLVER QUERIES</p>
              <p class="text-2xl font-bold text-app-text-bright mt-1 font-mono">148</p>
            </div>
            <div class="w-10 h-10 bg-app-input-bg border border-app-border rounded-lg flex items-center justify-center text-green-400">
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 10V3L4 14h7v7l9-11h-7z"/>
              </svg>
            </div>
          </div>

          <div class="bg-app-surface/80 border border-app-border p-4 rounded-xl flex items-center justify-between">
            <div>
              <p class="text-[9px] text-app-muted uppercase tracking-widest font-semibold">STABILITY RATING</p>
              <p class="text-2xl font-bold text-green-400 mt-1 font-mono">99.8%</p>
            </div>
            <div class="w-10 h-10 bg-app-input-bg border border-app-border rounded-lg flex items-center justify-center text-green-400">
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z"/>
              </svg>
            </div>
          </div>

          <div class="bg-app-surface/80 border border-app-border p-4 rounded-xl flex items-center justify-between">
            <div>
              <p class="text-[9px] text-app-muted uppercase tracking-widest font-semibold">CLOUD STORAGE</p>
              <p class="text-2xl font-bold text-[#4f98a3] mt-1 font-mono">CONNECTED</p>
            </div>
            <div class="w-10 h-10 bg-app-input-bg border border-app-border rounded-lg flex items-center justify-center text-[#4f98a3]">
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 15a4 4 0 004 4h9a5 5 0 10-.1-9.999 5.002 5.002 0 10-9.78 2.096A4.001 4.001 0 003 15z"/>
              </svg>
            </div>
          </div>
        </section>

        <!-- Project Grid Area -->
        <section class="space-y-4">
          <div class="flex items-center justify-between">
            <h3 class="text-xs font-bold uppercase tracking-widest text-app-muted">ACTIVE ENGINE DESIGNS</h3>
            <span class="text-[10px] text-app-muted font-semibold font-mono">COUNT: {{ projectService.projectsList().length }}</span>
          </div>

          <!-- Skeleton Loaders -->
          @if (projectService.isLoadingProjects()) {
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              @for (i of [1, 2, 3]; track i) {
                <div class="bg-app-surface/80 border border-app-border rounded-2xl p-6 h-48 animate-pulse flex flex-col justify-between">
                  <div class="space-y-3">
                    <div class="h-4 bg-app-surface-hover rounded w-1/2"></div>
                    <div class="h-3 bg-app-surface-hover rounded w-5/6"></div>
                    <div class="h-3 bg-app-surface-hover rounded w-2/3"></div>
                  </div>
                  <div class="h-8 bg-app-surface-hover rounded w-1/3"></div>
                </div>
              }
            </div>
          } @else if (projectService.projectsList().length === 0) {
            
            <!-- Beautiful Animated Empty State -->
            <div class="bg-app-surface/30 border border-app-border rounded-2xl p-12 text-center max-w-xl mx-auto flex flex-col items-center justify-center space-y-6">
              
              <!-- Animated Grid & Generator SVG -->
              <svg class="w-32 h-32 text-app-muted animate-pulse" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364-6.364l-.707.707M6.343 17.657l-.707.707m0-11.314l.707.707m11.314 11.314l.707-.707M12 8a4 4 0 100 8 4 4 0 000-8z" />
                <circle cx="12" cy="12" r="2" fill="currentColor" class="animate-ping" />
              </svg>
              
              <div>
                <h4 class="text-app-text-bright font-bold text-sm uppercase tracking-wider">No Active Power System Models</h4>
                <p class="text-xs text-app-muted mt-2 max-w-md mx-auto">Create your first offline-capable, server-synced power system design. Place generators, loads, and buses, and run active simulation diagnostics immediately.</p>
              </div>

              <button 
                (click)="showCreateModal.set(true)"
                class="px-4 py-2 bg-[#4f98a3] hover:bg-app-accent-hover text-gray-950 font-bold text-xs uppercase tracking-widest rounded-lg flex items-center justify-center gap-2 transition-all cursor-pointer"
              >
                <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M12 4v16m8-8H4"/>
                </svg>
                Bootstrap Grid
              </button>
            </div>

          } @else {
            
            <!-- Real Projects Grid -->
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              
              @for (project of projectService.projectsList(); track project.id) {
                <div 
                  class="bg-app-surface/80 hover:bg-app-surface border border-app-border hover:border-[#4f98a3]/40 rounded-2xl p-6 shadow-md hover:shadow-2xl transition-all flex flex-col justify-between h-52 group relative"
                >
                  <div>
                    <div class="flex items-start justify-between">
                      <div>
                        <h4 class="text-base font-bold text-app-text-bright group-hover:text-[#4f98a3] transition-colors leading-tight">{{ project.name }}</h4>
                        <p class="text-[10px] text-[#4f98a3] font-mono tracking-wider mt-1 uppercase">ID: {{ project.id }}</p>
                      </div>
                      
                      <!-- Delete Button -->
                      <button 
                        (click)="deleteProject($event, project.id)"
                        class="p-1.5 bg-app-input-bg border border-app-border hover:border-red-500/30 hover:bg-red-500/10 text-app-muted hover:text-red-400 rounded-lg transition-all cursor-pointer"
                        title="Decommission project"
                      >
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/>
                        </svg>
                      </button>
                    </div>
                    <p class="text-xs text-app-muted mt-3 line-clamp-2">{{ project.description || 'No supplementary telemetry notes defined.' }}</p>
                  </div>

                  <div class="border-t border-app-border/60 pt-4 flex items-center justify-between mt-4">
                    <span class="text-[9px] text-app-muted uppercase tracking-widest font-mono">
                      Updated: {{ project.updatedAt | date:'yyyy-MM-dd HH:mm' }}
                    </span>
                    
                    <button 
                      (click)="openProject(project.id)"
                      class="px-3.5 py-1.5 bg-[#4f98a3]/10 hover:bg-[#4f98a3] text-[#4f98a3] hover:text-gray-950 border border-[#4f98a3]/30 hover:border-[#4f98a3] rounded-lg text-xs uppercase tracking-widest font-bold transition-all flex items-center gap-1.5 cursor-pointer"
                    >
                      Open Canvas
                      <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M9 5l7 7-7 7"/>
                      </svg>
                    </button>
                  </div>
                </div>
              }

            </div>
          }
        </section>
      </main>

      <!-- Create Project Modal -->
      @if (showCreateModal()) {
        <div class="fixed inset-0 bg-app-bg/80 backdrop-blur-sm flex items-center justify-center p-4 z-50">
          <div class="w-full max-w-md bg-app-surface border border-app-border rounded-2xl p-6 shadow-2xl relative">
            <h3 class="text-lg font-bold text-app-text-bright uppercase tracking-wider mb-4">Bootstrap Grid Model</h3>
            
            <div class="space-y-4">
              <div>
                <label for="proj-name" class="block text-[10px] uppercase text-app-muted tracking-widest font-semibold mb-2">PROJECT NAME</label>
                <input 
                  id="proj-name"
                  type="text" 
                  #newName
                  placeholder="e.g. West Coast Power Grid"
                  class="w-full bg-app-input-bg border border-app-border focus:border-[#4f98a3] rounded-lg p-2.5 text-xs text-app-text-bright"
                >
              </div>

              <div>
                <label for="proj-desc" class="block text-[10px] uppercase text-app-muted tracking-widest font-semibold mb-2">DESCRIPTION</label>
                <textarea 
                  id="proj-desc"
                  #newDesc
                  rows="3"
                  placeholder="Primary substation topology and reactive loads..."
                  class="w-full bg-app-input-bg border border-app-border focus:border-[#4f98a3] rounded-lg p-2.5 text-xs text-app-text-bright resize-none"
                ></textarea>
              </div>
            </div>

            <div class="flex items-center justify-end gap-3 mt-6 border-t border-app-border/80 pt-4">
              <button 
                (click)="showCreateModal.set(false)"
                class="px-4 py-2 bg-app-input-bg border border-app-border hover:bg-app-surface-hover text-xs uppercase tracking-widest font-bold text-app-muted rounded-lg cursor-pointer"
              >
                Cancel
              </button>
              <button 
                (click)="handleCreate(newName.value, newDesc.value)"
                class="px-4 py-2 bg-[#4f98a3] hover:bg-app-accent-hover text-gray-950 text-xs uppercase tracking-widest font-bold rounded-lg cursor-pointer"
              >
                Deploy Project
              </button>
            </div>
          </div>
        </div>
      }

    </div>
  `,
  styles: []
})
export class DashboardComponent {
  authService = inject(AuthService);
  projectService = inject(ProjectService);
  theme = inject(Theme);
  private router = inject(Router);

  showCreateModal = signal<boolean>(false);

  constructor() {
    if (!this.authService.isAuthenticated()) {
      this.router.navigate(['/login']);
    }
  }

  openProject(projectId: string) {
    this.projectService.selectProject(projectId);
    this.router.navigate(['/editor']);
  }

  deleteProject(event: Event, projectId: string) {
    event.stopPropagation();
    if (confirm('Are you absolutely certain you want to permanently decommission this grid model?')) {
      this.projectService.deleteProject(projectId);
    }
  }

  handleCreate(name: string, desc: string) {
    if (!name.trim()) return;
    this.projectService.createProject(name, desc);
    this.showCreateModal.set(false);
  }
}
