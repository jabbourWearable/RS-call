import { Injectable, signal, computed } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { Observable, Subject, tap, catchError, throwError } from 'rxjs';

import { environment } from '../../../environments/environment';
import {
    SignInRequest,
    AuthResponse,
    RefreshTokenResponse,
    CurrentUser,
} from './auth.models';
import { DataCacheService } from '../data-cache/data-cache.service';

@Injectable({ providedIn: 'root' })
export class AuthService {

    private readonly ACCESS_TOKEN_KEY = 'access_token';
    private readonly USER_KEY         = 'auth_user';

    // ─── Signals ────────────────────────────────────────────────────────────────

    private _currentUser = signal<CurrentUser | null>(this.loadUserFromStorage());

    /** Publicly readable current user */
    readonly currentUser = this._currentUser.asReadonly();

    /** True if we have a stored access token */
    readonly isLoggedIn = computed(() => !!this.getAccessToken());

    /** True if the current user's role is 'owner' */
    readonly isOwner = computed(() => this.currentUser()?.role === 'owner');

    // Flips to true once /auth/refresh fails — the interceptor checks this to
    // avoid firing another refresh on every subsequent 401, and pollers listen
    // to signedOut$ to stop their recurring requests.
    private _authDead = false;
    private readonly _signedOut$ = new Subject<void>();
    readonly signedOut$ = this._signedOut$.asObservable();
    isAuthDead(): boolean { return this._authDead; }

    // ─── Constructor ─────────────────────────────────────────────────────────────

    constructor(private http: HttpClient, private router: Router, private dataCache: DataCacheService) {}

    // ─── Sign In ─────────────────────────────────────────────────────────────────

    signIn(credentials: SignInRequest): Observable<AuthResponse> {
        return this.http
            .post<AuthResponse>(`${environment.apiUrl}/auth/sign-in`, credentials, {
                withCredentials: true, // send/receive cookies (refresh token)
            })
            .pipe(
                tap((res) => this.handleAuthSuccess(res)),
                catchError((err) => throwError(() => err))
            );
    }

    // ─── Sign Out ────────────────────────────────────────────────────────────────

    signOut(): Observable<any> {
        return this.http
            .post(`${environment.apiUrl}/auth/sign-out`, {}, { withCredentials: true })
            .pipe(
                tap(() => this.clearSession()),
                catchError(() => {
                    // Even if the request fails, clear local session
                    this.clearSession();
                    return throwError(() => new Error('Sign out failed'));
                })
            );
    }

    // ─── Refresh Token ───────────────────────────────────────────────────────────

    refreshToken(): Observable<RefreshTokenResponse> {
        return this.http
            .post<RefreshTokenResponse>(
                `${environment.apiUrl}/auth/refresh`,
                {}, // refresh_token is sent automatically via httpOnly cookie
                { withCredentials: true }
            )
            .pipe(
                tap((res) => {
                    localStorage.setItem(this.ACCESS_TOKEN_KEY, res.access_token);
                }),
                catchError((err) => {
                    // Refresh failed – force sign out and mark auth dead so
                    // the interceptor stops firing fresh /auth/refresh attempts.
                    this._authDead = true;
                    this.clearSession();
                    this.router.navigate(['/authentication/sign-in']);
                    return throwError(() => err);
                })
            );
    }

    // ─── Get Current User (from API) ─────────────────────────────────────────────

    fetchCurrentUser(): Observable<CurrentUser> {
        return this.http
            .get<CurrentUser>(`${environment.apiUrl}/auth/me`, { withCredentials: true })
            .pipe(
                tap((user) => {
                    this._currentUser.set(user);
                    localStorage.setItem(this.USER_KEY, JSON.stringify(user));
                }),
                catchError((err) => throwError(() => err))
            );
    }

    // ─── Get all users in caller's organization ──────────────────────────────────

    getOrgUsers(): Observable<CurrentUser[]> {
        return this.http.get<CurrentUser[]>(`${environment.apiUrl}/auth/users`);
    }

    // ─── Token Helpers ───────────────────────────────────────────────────────────

    getAccessToken(): string | null {
        return localStorage.getItem(this.ACCESS_TOKEN_KEY);
    }

    // ─── Private Helpers ─────────────────────────────────────────────────────────

    private handleAuthSuccess(res: AuthResponse): void {
        // Re-arm auth: a successful sign-in clears any prior dead-auth flag.
        this._authDead = false;

        // Store access_token in localStorage only
        // refresh_token is set as httpOnly cookie by the backend — never touches JS
        localStorage.setItem(this.ACCESS_TOKEN_KEY, res.access_token);

        // Store minimal user info locally
        const userSnapshot: CurrentUser = {
            user_id: res.user_id,
            org_id: res.org_id,
            email: '',
            full_name: '',
            role: res.role,
            is_active: true,
            last_login_at: null,
            created_at: '',
            org_timezone: res.org_timezone || 'Asia/Jerusalem',
        };
        this._currentUser.set(userSnapshot);
        localStorage.setItem(this.USER_KEY, JSON.stringify(userSnapshot));
    }

    /** Synchronous accessor used by OrgDatePipe and TimezoneService.
     *  Falls back to UTC when no user is loaded so dates never render
     *  with a misleading wall-clock label. */
    getOrgTimezone(): string {
        return this._currentUser()?.org_timezone ?? 'UTC';
    }

    private clearSession(): void {
        localStorage.removeItem(this.ACCESS_TOKEN_KEY);
        localStorage.removeItem(this.USER_KEY);
        this._currentUser.set(null);
        this.dataCache.clear();
        // Notify long-running subscribers (notification poll, roll poll, …) to
        // stop hitting the backend with requests that will only 401.
        this._signedOut$.next();
    }

    private loadUserFromStorage(): CurrentUser | null {
        try {
            const raw = localStorage.getItem(this.USER_KEY);
            return raw ? (JSON.parse(raw) as CurrentUser) : null;
        } catch {
            return null;
        }
    }
}
