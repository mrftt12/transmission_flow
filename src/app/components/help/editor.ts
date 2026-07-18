import { Component } from '@angular/core';

@Component({
  selector: 'app-help-editor',
  standalone: true,
  template: `
    <article class="space-y-4">
      <h1 class="text-xl font-bold tracking-tight text-app-text-bright uppercase">Editor Guide</h1>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Canvas and tools</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li>Use pointer to select/move objects; use tool buttons to add buses, generators, loads, lines, transformers.</li>
          <li>Line and transformer creation depends on selecting endpoints in the expected order.</li>
          <li>Zoom and pan are handled through standard mouse interactions.</li>
          <li>Telemetry chips in the header provide quick model sanity checks.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Panel layout</h2>
        <ul class="space-y-2 text-sm text-app-muted pl-4 list-disc">
          <li><strong>West toolbar:</strong> construction mode controls and node/asset actions.</li>
          <li><strong>Center canvas:</strong> topology and rendering modes (SLD/Map).</li>
          <li><strong>East panel:</strong> parameter/property editing for selected objects.</li>
          <li><strong>South panel:</strong> execution logs and result summaries.</li>
        </ul>
      </section>

      <section class="space-y-2">
        <h2 class="text-sm uppercase tracking-widest text-app-text-bright font-semibold">Good editing habits</h2>
        <p class="text-sm text-app-muted">
          Keep IDs and metadata stable when editing in place. When testing variants, duplicate the project
          or note timestamped changes before rerunning analysis.
        </p>
      </section>
    </article>
  `
})
export class HelpEditorComponent {}
