import { Routes } from '@angular/router';
import { LoginComponent } from './components/login/login';
import { DashboardComponent } from './components/dashboard/dashboard';
import { EditorComponent } from './components/editor/editor';
import { HelpComponent } from './components/help/help';
import { HelpOverviewComponent } from './components/help/overview';
import { HelpGettingStartedComponent } from './components/help/getting-started';
import { HelpNavigationComponent } from './components/help/navigation';
import { HelpEditorComponent } from './components/help/editor';
import { HelpAnalysisComponent } from './components/help/analysis';
import { HelpResultsComponent } from './components/help/results';
import { HelpTroubleshootingComponent } from './components/help/troubleshooting';

export const routes: Routes = [
  { path: 'login', component: LoginComponent },
  { path: 'dashboard', component: DashboardComponent },
  { path: 'editor', component: EditorComponent },
  {
    path: 'help',
    component: HelpComponent,
    children: [
      { path: '', redirectTo: 'overview', pathMatch: 'full' },
      { path: 'overview', component: HelpOverviewComponent },
      { path: 'getting-started', component: HelpGettingStartedComponent },
      { path: 'navigation', component: HelpNavigationComponent },
      { path: 'editor', component: HelpEditorComponent },
      { path: 'analysis', component: HelpAnalysisComponent },
      { path: 'results', component: HelpResultsComponent },
      { path: 'troubleshooting', component: HelpTroubleshootingComponent },
    ],
  },
  { path: '', redirectTo: 'login', pathMatch: 'full' },
  { path: '**', redirectTo: 'login' }
];
