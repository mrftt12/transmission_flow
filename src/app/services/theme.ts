import { Injectable, signal, effect } from '@angular/core';

@Injectable({
  providedIn: 'root'
})
export class Theme {
  currentTheme = signal<'dark' | 'light'>(this.getInitialTheme());

  constructor() {
    // Apply theme whenever it changes
    effect(() => {
      const theme = this.currentTheme();
      if (typeof window !== 'undefined') {
        const root = document.documentElement;
        if (theme === 'light') {
          root.classList.add('light-mode');
          localStorage.setItem('power_system_theme', 'light');
        } else {
          root.classList.remove('light-mode');
          localStorage.setItem('power_system_theme', 'dark');
        }
      }
    });
  }

  toggleTheme() {
    this.currentTheme.update(t => t === 'dark' ? 'light' : 'dark');
  }

  private getInitialTheme(): 'dark' | 'light' {
    if (typeof window !== 'undefined') {
      const stored = localStorage.getItem('power_system_theme');
      if (stored === 'light' || stored === 'dark') {
        return stored;
      }
      // Default to dark mode
      return 'dark';
    }
    return 'dark';
  }
}
