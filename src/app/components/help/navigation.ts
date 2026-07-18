import { Component } from '@angular/core';

@Component({
  selector: 'app-help-navigation',
  standalone: true,
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Navigation</h1>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Top-level routes</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li><span class="text-app-text">/dashboard</span> — list and open projects</li>
          <li><span class="text-app-text">/editor</span> — active workspace and analysis tools</li>
          <li><span class="text-app-text">/help/*</span> — this help center and topic pages</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Common flows</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Dashboard → Open Canvas → Editor</li>
          <li>Editor → Simulate job → wait for completion event</li>
          <li>Need help mid-task → click <strong>Help</strong> in header</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">What to keep in sync</h2>
        <p class="text-sm text-app-muted">
          Project metadata, grid assets, and simulation settings should remain consistent before each run.
          If one panel looks stale, refresh state by re-selecting the project or reopening the canvas.
        </p>
      </section>
    </article>
  `
})
export class HelpNavigationComponent {}
