import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ReactiveFormsModule, FormBuilder, Validators, FormGroup } from '@angular/forms';
import { Router, RouterModule } from '@angular/router';
import { AuthService } from '../../services/auth.service';

@Component({
  selector: 'app-login',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule, RouterModule],
  template: `
    <div class="min-h-screen w-full bg-[#0A0C0E] bg-[radial-gradient(#1A2026_1px,transparent_1px)] [background-size:24px_24px] flex items-center justify-center p-4 text-[#E0E0E0] font-sans">
      
      <!-- Frosted Glass Card -->
      <div class="w-full max-w-md bg-[#12161B]/85 backdrop-blur-md border border-[#4f98a3]/20 rounded-2xl p-8 shadow-2xl relative overflow-hidden">
        
        <!-- Subtle gradient border line on top -->
        <div class="absolute top-0 left-0 w-full h-[2px] bg-gradient-to-r from-transparent via-[#4f98a3]/60 to-transparent"></div>

        <!-- App Logo & Title -->
        <div class="text-center mb-8">
          <div class="w-12 h-12 bg-[#4f98a3] rounded-xl flex items-center justify-center mx-auto mb-3 shadow-[0_0_20px_rgba(79,152,163,0.3)]">
            <svg class="w-7 h-7 text-[#0A0C0E]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M13 10V3L4 14h7v7l9-11h-7z"/>
            </svg>
          </div>
          <h1 class="text-2xl font-bold text-white uppercase tracking-wider">Power System Suite</h1>
          <p class="text-xs text-[#4f98a3]/80 uppercase tracking-widest mt-1">Grid Simulation & Analysis Workspace</p>
        </div>

        @if (errorMsg()) {
          <div class="mb-4 p-3 bg-red-950/40 border border-red-500/30 rounded-lg text-xs text-red-400 flex items-center gap-2">
            <svg class="w-4 h-4 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"/>
            </svg>
            <span>{{ errorMsg() }}</span>
          </div>
        }

        @if (successMsg()) {
          <div class="mb-4 p-3 bg-green-950/40 border border-green-500/30 rounded-lg text-xs text-green-400 flex items-center gap-2">
            <svg class="w-4 h-4 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"/>
            </svg>
            <span>{{ successMsg() }}</span>
          </div>
        }

        @if (!showForgotPassword()) {
          <!-- Credential Login Form -->
          <form [formGroup]="loginForm" (ngSubmit)="onSubmit()" class="space-y-5">
            <div>
              <label for="login-email" class="block text-[10px] uppercase text-gray-400 tracking-widest font-semibold mb-2">ENGINEER EMAIL</label>
              <div class="relative">
                <input 
                  id="login-email"
                  type="email" 
                  formControlName="email"
                  placeholder="name@organization.com"
                  class="w-full bg-[#0A0C0E]/80 border border-gray-700 focus:border-[#4f98a3] focus:ring-1 focus:ring-[#4f98a3] rounded-lg p-3 text-xs text-white placeholder-gray-600 transition-all font-mono"
                >
              </div>
            </div>

            <div>
              <div class="flex items-center justify-between mb-2">
                <label for="login-password" class="block text-[10px] uppercase text-gray-400 tracking-widest font-semibold">ACCESS PASSCODE</label>
                <button type="button" (click)="toggleForgotPassword(true)" class="text-[10px] text-[#4f98a3] hover:underline font-semibold uppercase">FORGOT?</button>
              </div>
              <input 
                id="login-password"
                type="password" 
                formControlName="password"
                placeholder="••••••••••••"
                class="w-full bg-[#0A0C0E]/80 border border-gray-700 focus:border-[#4f98a3] focus:ring-1 focus:ring-[#4f98a3] rounded-lg p-3 text-xs text-white placeholder-gray-600 transition-all font-mono"
              >
            </div>

            <button 
              type="submit" 
              [disabled]="isLoading() || loginForm.invalid"
              class="w-full py-3 bg-[#4f98a3] text-[#0A0C0E] hover:bg-[#3d7f8a] disabled:opacity-50 font-bold text-xs uppercase tracking-widest rounded-lg flex items-center justify-center gap-2 shadow-[0_0_20px_rgba(79,152,163,0.2)] transition-all cursor-pointer"
            >
              @if (isLoading()) {
                <svg class="animate-spin h-4 w-4 text-[#0A0C0E]" fill="none" viewBox="0 0 24 24">
                  <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                  <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                </svg>
                Authenticating...
              @} @else {
                <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M11 16l-4-4m0 0l4-4m-4 4h14m-5 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h7a3 3 0 013 3v1"/>
                </svg>
                Secure Login
              }
            </button>
          </form>

          <!-- Divider -->
          <div class="relative my-6 text-center">
            <span class="absolute inset-x-0 top-1/2 -translate-y-1/2 border-t border-gray-800"></span>
            <span class="relative bg-[#12161B] px-3 text-[9px] text-gray-500 uppercase tracking-widest">OAUTH PORTALS</span>
          </div>

          <!-- OAuth Social Logins -->
          <div class="grid grid-cols-2 gap-3">
            <button 
              type="button"
              (click)="loginWithOAuth('google')"
              class="p-2.5 bg-gray-900 border border-gray-800 rounded-lg hover:bg-gray-800 hover:border-gray-700 flex items-center justify-center gap-2 text-[10px] font-bold text-white uppercase tracking-wider transition-all cursor-pointer"
            >
              <!-- Google icon vector -->
              <svg class="w-3.5 h-3.5" viewBox="0 0 24 24">
                <path fill="#EA4335" d="M12 5.04c1.62 0 3.08.56 4.22 1.64l3.15-3.15C17.45 1.74 14.9 1 12 1 7.35 1 3.39 3.65 1.48 7.5l3.86 3C6.26 7.42 8.91 5.04 12 5.04z"/>
                <path fill="#4285F4" d="M23.49 12.27c0-.81-.07-1.59-.2-2.36H12v4.51h6.46c-.29 1.48-1.14 2.73-2.42 3.57l3.77 2.92c2.2-2.03 3.68-5.02 3.68-8.64z"/>
                <path fill="#FBBC05" d="M5.34 14.5c-.24-.72-.38-1.49-.38-2.3s.14-1.58.38-2.3L1.48 6.9C.53 8.78 0 10.84 0 13s.53 4.22 1.48 6.1l3.86-3.1z"/>
                <path fill="#34A853" d="M12 23c3.24 0 5.97-1.07 7.96-2.91l-3.77-2.92c-1.12.75-2.54 1.21-4.19 1.21-3.09 0-5.74-2.38-6.66-5.46L1.48 16.1C3.39 19.95 7.35 23 12 23z"/>
              </svg>
              Google
            </button>
            <button 
              type="button"
              (click)="loginWithOAuth('microsoft')"
              class="p-2.5 bg-gray-900 border border-gray-800 rounded-lg hover:bg-gray-800 hover:border-gray-700 flex items-center justify-center gap-2 text-[10px] font-bold text-white uppercase tracking-wider transition-all cursor-pointer"
            >
              <!-- Microsoft icon vector -->
              <svg class="w-3.5 h-3.5" viewBox="0 0 23 23">
                <rect x="0" y="0" width="11" height="11" fill="#F25022" />
                <rect x="12" y="0" width="11" height="11" fill="#7FBA00" />
                <rect x="0" y="12" width="11" height="11" fill="#00A4EF" />
                <rect x="12" y="12" width="11" height="11" fill="#FFB900" />
              </svg>
              Microsoft
            </button>
          </div>
        @} @else {
          <!-- Forgot Password Form -->
          <div class="space-y-5">
            <div class="text-left">
              <button (click)="toggleForgotPassword(false)" class="text-xs text-[#4f98a3] hover:underline flex items-center gap-1 uppercase tracking-widest font-bold mb-4">
                <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M15 19l-7-7 7-7"/>
                </svg>
                Back to Sign In
              </button>
              <h2 class="text-sm font-bold text-white uppercase tracking-wider">Recover Access Passcode</h2>
              <p class="text-[11px] text-gray-400 mt-1">Enter your registered engineer email address below. We'll send you an encrypted token link to reset your security credentials.</p>
            </div>

            <div>
              <label for="forgot-email" class="block text-[10px] uppercase text-gray-400 tracking-widest font-semibold mb-2">ENGINEER EMAIL</label>
              <input 
                id="forgot-email"
                type="email" 
                #forgotEmail
                placeholder="name@organization.com"
                class="w-full bg-[#0A0C0E]/80 border border-gray-700 focus:border-[#4f98a3] focus:ring-1 focus:ring-[#4f98a3] rounded-lg p-3 text-xs text-white placeholder-gray-600 transition-all font-mono"
              >
            </div>

            <button 
              type="button" 
              [disabled]="isLoading()"
              (click)="handleForgotPassword(forgotEmail.value)"
              class="w-full py-3 bg-[#4f98a3] text-[#0A0C0E] hover:bg-[#3d7f8a] disabled:opacity-50 font-bold text-xs uppercase tracking-widest rounded-lg flex items-center justify-center gap-2 transition-all cursor-pointer"
            >
              Send Recovery Link
            </button>
          </div>
        }

        <div class="mt-8 text-center border-t border-gray-800/60 pt-4">
          <p class="text-[10px] text-gray-500 uppercase tracking-widest">
            Licensed to authorized personnel only.<br>
            Protected by secure 256-bit elliptic-curve cryptography.
          </p>
        </div>
      </div>
    </div>
  `,
  styles: []
})
export class LoginComponent {
  private fb = inject(FormBuilder);
  private authService = inject(AuthService);
  private router = inject(Router);

  loginForm: FormGroup;
  isLoading = signal<boolean>(false);
  showForgotPassword = signal<boolean>(false);
  errorMsg = signal<string | null>(null);
  successMsg = signal<string | null>(null);

  constructor() {
    this.loginForm = this.fb.group({
      email: ['engineer@grid.org', [Validators.required, Validators.email]],
      password: ['electrisim2026', [Validators.required, Validators.minLength(6)]]
    });
  }

  toggleForgotPassword(show: boolean): void {
    this.showForgotPassword.set(show);
    this.errorMsg.set(null);
    this.successMsg.set(null);
  }

  onSubmit(): void {
    if (this.loginForm.invalid) return;

    this.isLoading.set(true);
    this.errorMsg.set(null);
    this.successMsg.set(null);

    const { email, password } = this.loginForm.value;

    this.authService.login(email, password).subscribe({
      next: (res) => {
        this.isLoading.set(false);
        if (res.success) {
          this.successMsg.set('Identity verified. Synchronizing workspaces...');
          setTimeout(() => {
            this.router.navigate(['/dashboard']);
          }, 800);
        } else {
          this.errorMsg.set(res.error || 'Invalid credentials or unauthorized terminal.');
        }
      },
      error: (err) => {
        this.isLoading.set(false);
        this.errorMsg.set('Failed to contact auth directory: ' + err.message);
      }
    });
  }

  loginWithOAuth(provider: 'google' | 'microsoft'): void {
    this.isLoading.set(true);
    this.errorMsg.set(null);
    this.successMsg.set(null);

    setTimeout(() => {
      this.isLoading.set(false);
      this.authService.loginOAuth(provider);
    }, 1000);
  }

  handleForgotPassword(email: string): void {
    if (!email || !email.includes('@')) {
      this.errorMsg.set('Please provide a valid engineer email address.');
      return;
    }

    this.isLoading.set(true);
    this.errorMsg.set(null);
    this.successMsg.set(null);

    this.authService.forgotPassword(email).subscribe({
      next: (res) => {
        this.isLoading.set(false);
        if (res.success) {
          this.successMsg.set('A security recovery token has been transmitted.');
          this.toggleForgotPassword(false);
        } else {
          this.errorMsg.set(res.error || 'Failed to transmit recovery link.');
        }
      },
      error: () => {
        this.isLoading.set(false);
        this.errorMsg.set('Network timeout. Please retry.');
      }
    });
  }
}
