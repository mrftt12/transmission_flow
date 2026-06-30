import { Injectable, signal, computed, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { Observable, tap, catchError, of } from 'rxjs';

export interface User {
  id: string;
  email: string;
  name: string;
  role: string;
}

export interface AuthResponse {
  success: boolean;
  data?: {
    token: string;
    user: User;
  };
  error?: string;
}

export interface ForgotPasswordResponse {
  success: boolean;
  data?: {
    message: string;
  };
  error?: string;
}

@Injectable({
  providedIn: 'root'
})
export class AuthService {
  private http = inject(HttpClient);
  private router = inject(Router);

  // Signals for state management
  private tokenSignal = signal<string | null>(this.getStoredToken());
  private userSignal = signal<User | null>(this.getStoredUser());

  token = computed(() => this.tokenSignal());
  user = computed(() => this.userSignal());
  isAuthenticated = computed(() => !!this.tokenSignal());

  private getStoredToken(): string | null {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('electrisim_token');
    }
    return null;
  }

  private getStoredUser(): User | null {
    if (typeof window !== 'undefined') {
      const u = localStorage.getItem('electrisim_user');
      return u ? JSON.parse(u) as User : null;
    }
    return null;
  }

  login(email: string, password: string): Observable<AuthResponse> {
    return this.http.post<AuthResponse>('/api/v1/auth/login', { email, password }).pipe(
      tap(res => {
        if (res.success && res.data?.token) {
          this.setSession(res.data.token, res.data.user);
        }
      })
    );
  }

  loginOAuth(provider: 'google' | 'microsoft'): void {
    // Simulate OAuth callback
    const dummyUser: User = {
      id: 'oauth-123',
      email: `${provider}-user@gmail.com`,
      name: `${provider.charAt(0).toUpperCase() + provider.slice(1)} Engineer`,
      role: 'Grid Architect'
    };
    const dummyToken = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.dummy_oauth_token';
    this.setSession(dummyToken, dummyUser);
    this.router.navigate(['/dashboard']);
  }

  forgotPassword(email: string): Observable<ForgotPasswordResponse> {
    return this.http.post<ForgotPasswordResponse>('/api/v1/auth/forgot-password', { email }).pipe(
      catchError(err => of({ success: false, error: (err as Error).message }))
    );
  }


  logout(): void {
    if (typeof window !== 'undefined') {
      localStorage.removeItem('electrisim_token');
      localStorage.removeItem('electrisim_user');
    }
    this.tokenSignal.set(null);
    this.userSignal.set(null);
    this.router.navigate(['/login']);
  }

  private setSession(token: string, user: User): void {
    if (typeof window !== 'undefined') {
      localStorage.setItem('electrisim_token', token);
      localStorage.setItem('electrisim_user', JSON.stringify(user));
    }
    this.tokenSignal.set(token);
    this.userSignal.set(user);
  }
}
