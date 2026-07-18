import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink, RouterLinkActive, RouterModule } from '@angular/router';

@Component({
  selector: 'app-help',
  standalone: true,
  imports: [CommonModule, RouterLink, RouterLinkActive, RouterModule],
  template: `
    <div class="min-h-screen bg-app-bg text-app-text font-sans">
      <header class="h-14 flex items-center justify-between px-6 border-b border-app-border bg-app-surface/90 backdrop-blur-md">
        <div class="text-xs font-bold uppercase tracking-wider">
          <span class="text-app-text-bright">Power System Suite</span>
          <span class="text-[#4f98a3] ml-2 font-mono">Help Center</span>
        </div>
        <a
          routerLink="/dashboard"
          class="px-3 py-1.5 bg-app-surface-hover border border-app-border rounded-lg text-[10px] uppercase font-bold tracking-widest hover:bg-[#4f98a3]/10 transition-all"
        >
          Return to Dashboard
        </a>
      </header>

      <main class="max-w-6xl mx-auto px-4 md:px-6 py-5 md:py-8">
        <div class="grid grid-cols-1 lg:grid-cols-[230px_1fr] gap-4">
          <aside class="bg-app-surface border border-app-border rounded-2xl p-3 h-fit lg:sticky lg:top-3">
            <div class="text-[9px] uppercase text-gray-400 tracking-widest font-bold px-2 pb-3 border-b border-app-border">
              Help Topics
            </div>
            <nav class="mt-3 flex flex-col gap-1">
              <a
                routerLink="/help/overview"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                [routerLinkActiveOptions]="{ exact: true }"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Overview
              </a>
              <a
                routerLink="/help/getting-started"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Getting Started
              </a>
              <a
                routerLink="/help/navigation"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Navigation
              </a>
              <a
                routerLink="/help/editor"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Editor Guide
              </a>
              <a
                routerLink="/help/analysis"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Analysis & Solver
              </a>
              <a
                routerLink="/help/results"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Results Interpretation
              </a>
              <a
                routerLink="/help/troubleshooting"
                routerLinkActive="bg-[#4f98a3] text-[#0A0C0E] border-[#4f98a3]"
                class="px-3 py-2 rounded-lg border border-transparent text-left text-[10px] uppercase tracking-widest font-bold transition-all hover:border-[#4f98a3] hover:bg-[#4f98a3]/10"
              >
                Troubleshooting
              </a>
            </nav>
          </aside>
          <section class="bg-app-surface border border-app-border rounded-2xl p-5 md:p-6">
            <router-outlet />
          </section>
        </div>
      </main>
    </div>
  `
})
export class HelpComponent {}
