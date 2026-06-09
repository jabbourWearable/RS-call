import { Injectable, OnDestroy } from '@angular/core';
import { firstValueFrom, Observable, Subject, Subscription } from 'rxjs';

import { fetchEventSource } from '@microsoft/fetch-event-source';

import { environment } from '../../../environments/environment';
import { AuthService } from '../auth/auth.service';
import { LiveCallEvent } from './live-events.models';

/**
 * Single per-session SSE connection to GET /api/v1/events/stream.
 *
 * Opens with the Bearer access token (native EventSource cannot set custom
 * headers — see specs/020-redis-integration/research.md R3). Exposes
 * `events$` for consumers (call card, call detail, inbound notifications).
 *
 * Reconnect policy:
 *  * Transient disconnect → @microsoft/fetch-event-source retries with its
 *    default backoff.
 *  * 401 → caller's request was unauthorized; we let the auth interceptor
 *    refresh and the next `start()` reopens the stream.
 *  * 503 → live channel down. Back off 30s → 60s → 5min (capped). Polling
 *    backstops keep working during this state.
 *  * `event: terminated` from the server → server is asking us to stop; do
 *    NOT retry.
 *  * `auth.signedOut$` → abort the controller and complete the subject.
 */
@Injectable({ providedIn: 'root' })
export class LiveEventsService implements OnDestroy {

    private readonly _events$ = new Subject<LiveCallEvent>();
    readonly events$: Observable<LiveCallEvent> = this._events$.asObservable();

    private controller: AbortController | null = null;
    private signedOutSub: Subscription | null = null;

    private backoffMs = 0;          // current 503 backoff
    private readonly BACKOFF_STEPS = [30_000, 60_000, 300_000];
    private backoffTimer: ReturnType<typeof setTimeout> | null = null;

    private authRefreshAttempts = 0;
    private readonly MAX_AUTH_REFRESH_ATTEMPTS = 3;

    constructor(private auth: AuthService) {}

    start(): void {
        if (this.controller) return;
        if (this.auth.isAuthDead()) return;

        const token = this.auth.getAccessToken();
        if (!token) return;

        this.signedOutSub ??= this.auth.signedOut$.subscribe(() => this.stop());

        this.openStream(token);
    }

    stop(): void {
        if (this.backoffTimer) {
            clearTimeout(this.backoffTimer);
            this.backoffTimer = null;
        }
        this.backoffMs = 0;
        this.signedOutSub?.unsubscribe();
        this.signedOutSub = null;
        this.controller?.abort();
        this.controller = null;
    }

    private openStream(token: string): void {
        const ctrl = new AbortController();
        this.controller = ctrl;

        const url = `${environment.apiUrl}${environment.eventsStreamPath}`;

        // fetchEventSource returns a Promise that resolves on close. We
        // intentionally don't await it; behavior is event-driven.
        void fetchEventSource(url, {
            method: 'GET',
            headers: { 'Authorization': `Bearer ${token}` },
            signal: ctrl.signal,
            openWhenHidden: true,

            onopen: async (res) => {
                if (res.status === 200) {
                    this.backoffMs = 0;
                    this.authRefreshAttempts = 0;
                    return;
                }
                if (res.status === 401) {
                    ctrl.abort();
                    this.controller = null;
                    this.scheduleAuthRefreshAndReopen();
                    throw new Error('events_stream_unauthorized');
                }
                if (res.status === 503) {
                    this.scheduleBackoffReopen();
                    ctrl.abort();
                    throw new Error('events_stream_unavailable');
                }
                ctrl.abort();
                throw new Error(`events_stream_unexpected_status_${res.status}`);
            },

            onmessage: (ev) => {
                if (ev.event === 'terminated') {
                    ctrl.abort();
                    this.controller = null;
                    if (ev.data) {
                        try {
                            const payload = JSON.parse(ev.data) as { reason?: string };
                            if (payload.reason === 'auth_expired') {
                                this.scheduleAuthRefreshAndReopen();
                                return;
                            }
                        } catch { /* non-JSON terminated payload — stop cleanly */ }
                    }
                    return;
                }
                if (!ev.data) return;
                try {
                    const payload = JSON.parse(ev.data) as LiveCallEvent;
                    this._events$.next(payload);
                } catch {
                    // Drop unparseable frames silently in prod.
                    if (!environment.production) {
                        console.warn('[LiveEvents] failed to parse frame', ev.data);
                    }
                }
            },

            onerror: (_err) => {
                // Returning a number lets fetchEventSource retry after that
                // many ms; throwing stops it. For unknown errors we let it
                // retry with its default backoff.
                // Default behavior: retry with built-in backoff.
            },

            onclose: () => {
                // The server closed the stream cleanly (e.g., shutdown). Mark
                // ourselves as not running so a future start() can re-open.
                if (this.controller === ctrl) {
                    this.controller = null;
                }
            },
        });
    }

    private scheduleAuthRefreshAndReopen(): void {
        if (this.auth.isAuthDead()) return;
        if (this.authRefreshAttempts >= this.MAX_AUTH_REFRESH_ATTEMPTS) return;
        this.authRefreshAttempts++;

        void firstValueFrom(this.auth.refreshToken()).then(
            () => {
                const token = this.auth.getAccessToken();
                if (token && !this.auth.isAuthDead() && !this.controller) {
                    this.openStream(token);
                }
            },
            () => {
                // Refresh failed — auth.refreshToken() already navigates to sign-in
                // and sets _authDead. Nothing more to do.
            },
        );
    }

    private scheduleBackoffReopen(): void {
        const idx = this.BACKOFF_STEPS.findIndex((s) => s > this.backoffMs);
        this.backoffMs =
            idx === -1
                ? this.BACKOFF_STEPS[this.BACKOFF_STEPS.length - 1]
                : this.BACKOFF_STEPS[idx];

        if (this.backoffTimer) clearTimeout(this.backoffTimer);
        this.backoffTimer = setTimeout(() => {
            this.backoffTimer = null;
            const token = this.auth.getAccessToken();
            if (token && !this.auth.isAuthDead()) {
                this.openStream(token);
            }
        }, this.backoffMs);
    }

    ngOnDestroy(): void {
        this.stop();
        this._events$.complete();
    }
}
