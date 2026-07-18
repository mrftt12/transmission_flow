import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-help-overview',
  standalone: true,
  imports: [CommonModule, RouterLink],
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Help Center Overview</h1>
      <p class="text-sm text-app-muted leading-relaxed">
        Welcome to the Power System Suite help system. Use the left navigation to jump directly to
        setup, editor mechanics, solver flow, and troubleshooting guidance.
      </p>

      <section class="space-y-3">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">What this app does</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Manage transmission network projects and persist them to the backend.</li>
          <li>Build/modify network topology with buses, generators, loads, lines, and transformers.</li>
          <li>Run power-flow, OPF, and contingency analysis jobs from the workspace.</li>
          <li>Review results and monitor quality indicators inside the editor dashboard.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Where to start</h2>
        <p class="text-sm text-app-muted">
          If you are new to the app, begin with <a routerLink="/help/getting-started"
          class="text-[#4f98a3] underline">Getting Started</a>, then open <a routerLink="/help/navigation"
          class="text-[#4f98a3] underline">Navigation</a>.
        </p>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Underlying principles</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>The UI and solver are connected by a shared <span class="text-app-text">grid state</span> model.</li>
          <li>Edits update local state first; use <span class="text-app-text">Save Changes</span> to persist the network to the backend.</li>
          <li>Analysis calls are asynchronous jobs: submit, wait/poll for completion, then render result payload.</li>
          <li>Safety checks are rule-based thresholds and fallback messages for missing/invalid model elements.</li>
        </ul>
      </section>
    </article>
  `,
})
export class HelpOverviewComponent {}
