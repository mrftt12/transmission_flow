import { Component } from '@angular/core';

@Component({
  selector: 'app-help-troubleshooting',
  standalone: true,
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Troubleshooting</h1>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Common issues</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Help button sends you to <span class="text-app-text">/help</span> and now redirects to overview.</li>
          <li>Jobs may be pending if network validation fails before submission.</li>
          <li>Sudden unstable values often indicate inconsistent branch parameterization.</li>
          <li>Empty result sets usually mean early abort due to bad input.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Fast recovery flow</h2>
        <ol class="space-y-2 text-sm text-app-muted pl-6 list-decimal">
          <li>Save current progress.</li>
          <li>Validate topology and required fields.</li>
          <li>Re-run the same analysis with stricter convergence controls.</li>
          <li>Inspect logs before changing model architecture.</li>
        </ol>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Need deeper help?</h2>
        <p class="text-sm text-app-muted">
          Compare the same steps across Getting Started and Analysis pages first. Those usually
          cover 80% of workflow breakpoints.
        </p>
      </section>
    </article>
  `
})
export class HelpTroubleshootingComponent {}
