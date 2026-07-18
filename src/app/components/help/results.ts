import { Component } from '@angular/core';

@Component({
  selector: 'app-help-results',
  standalone: true,
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Results Interpretation</h1>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Key indicators</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Voltages close to 1.0 p.u. indicate nominal operation.</li>
          <li>Load/line utilization highlights bottlenecks and thermal stress.</li>
          <li>Direction and sign of flow indicate whether branch direction aligns with expectation.</li>
          <li>Solver logs expose iteration count and any fallback path used.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Heatmap and visualization</h2>
        <p class="text-sm text-app-muted">
          Use heatmap controls to spot outliers quickly. A gradient shift usually means
          concentration of voltage deviation, loading, or imbalance depending on mode.
        </p>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Export and follow-up</h2>
        <p class="text-sm text-app-muted">
          After reviewing results, save the project and optionally run a secondary scenario
          with adjusted setpoints to validate robustness before operator handoff.
        </p>
      </section>
    </article>
  `
})
export class HelpResultsComponent {}
