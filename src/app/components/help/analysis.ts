import { Component } from '@angular/core';

@Component({
  selector: 'app-help-analysis',
  standalone: true,
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Analysis & Solver</h1>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">How analysis jobs work</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>UI sends normalized network payload plus run options to the backend endpoint.</li>
          <li>Backend returns a job handle; frontend polls status until done.</li>
          <li>On completion, result data is fetched and rendered into charts/tables/indicators.</li>
          <li>If a job fails validation, expect a direct error event and no result payload.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Available modes</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Power Flow: AC basecase voltages, angles, and branch loading.</li>
          <li>Three-phase power flow: phase-level voltage and imbalance diagnostics.</li>
          <li>OPF: dispatch-aware optimization when feasible.</li>
          <li>N-1 / contingency modes: stress-test branch-out events.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Tuning tips</h2>
        <p class="text-sm text-app-muted">
          If convergence is unstable, reduce tolerance, increase iteration limits, and verify
          model grounding and reactive constraints before rerunning.
        </p>
      </section>
    </article>
  `
})
export class HelpAnalysisComponent {}
