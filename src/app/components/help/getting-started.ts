import { Component } from '@angular/core';

@Component({
  selector: 'app-help-getting-started',
  standalone: true,
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Getting Started</h1>
      <p class="text-sm text-app-muted leading-relaxed">
        This section covers first-run setup and the quickest route to your first analysis run.
      </p>

      <ol class="space-y-3 text-sm text-app-muted pl-6 list-decimal">
        <li>Sign in through <span class="text-app-text">/login</span> and go to the dashboard.</li>
        <li>Click <strong>Create Grid Workspace</strong> and add a descriptive name.</li>
        <li>Open a card using <strong>Open Canvas</strong>.</li>
        <li>In editor, add buses and tie assets with line/transformer tools.</li>
        <li>Run a solver from the analysis controls and wait for result state updates.</li>
      </ol>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">First-run checklist</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Use clear names for buses and components.</li>
          <li>Keep line and transformer parameters valid before solver launch.</li>
          <li>Save periodically when making major topology changes.</li>
          <li>Use troubleshooting tips if a job stalls in analysis.</li>
        </ul>
      </section>
    </article>
  `
})
export class HelpGettingStartedComponent {}
