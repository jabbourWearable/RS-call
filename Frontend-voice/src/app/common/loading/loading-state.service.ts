import { Injectable, OnDestroy, Signal, WritableSignal, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Observable, Subject, Subscription, fromEvent, merge } from 'rxjs';

import {
    LOADING_OFFLINE_REVEAL_MS,
    LOADING_STILL_WORKING_AT_MS,
    LOADING_TIMEOUT_AT_MS,
    LoadingPhase,
    PendingRequest,
    TabLoadingError,
    TabLoadingState,
} from './loading-state.types';

type RouteRef = string | ActivatedRoute;

const IDLE: Omit<TabLoadingState, 'routeKey'> = {
    phase: 'idle',
    seq: 0,
    startedAt: null,
    lastError: null,
};

interface InternalSlot {
    state: WritableSignal<TabLoadingState>;
    stillWorkingTimer: ReturnType<typeof setTimeout> | null;
    timeoutTimer: ReturnType<typeof setTimeout> | null;
    offlineTimer: ReturnType<typeof setTimeout> | null;
    /** Source observable of the most recent critical load — kept so `retry()` can re-run it. */
    lastSource: Observable<unknown> | null;
}

@Injectable({ providedIn: 'root' })
export class LoadingStateService implements OnDestroy {
    private readonly router = inject(Router);
    private readonly slots = new Map<string, InternalSlot>();
    private readonly pending = new Map<string, PendingRequest>();
    private readonly networkSub: Subscription;

    constructor() {
        this.networkSub = merge(
            fromEvent(window, 'offline'),
            fromEvent(window, 'online'),
        ).subscribe(() => this.onNetworkChange());
    }

    ngOnDestroy(): void {
        this.networkSub.unsubscribe();
        for (const [key] of this.slots) {
            this.clearTimers(key);
        }
        for (const p of this.pending.values()) {
            p.subscription.unsubscribe();
        }
    }

    /**
     * Subscribe to source$ and drive the per-route loading phase.
     * - Cancels any earlier in-flight critical request for the same route.
     * - Emits the latest response only (stale responses are discarded).
     */
    startCritical<T>(route: RouteRef, source$: Observable<T>): Observable<T> {
        const key = this.toKey(route);
        const slot = this.slot(key);

        // Cancel any in-flight request for this route and bump seq.
        this.pending.get(key)?.subscription.unsubscribe();
        this.clearTimers(key);

        const seq = slot.state().seq + 1;
        slot.state.set({
            routeKey: key,
            phase: 'loading',
            seq,
            startedAt: Date.now(),
            lastError: null,
        });
        slot.lastSource = source$ as Observable<unknown>;

        const proxy$ = new Subject<T>();

        // Drive the still-working transition.
        slot.stillWorkingTimer = setTimeout(() => {
            const s = slot.state();
            if (s.seq === seq && s.phase === 'loading') {
                slot.state.set({ ...s, phase: 'still-working' });
            }
        }, LOADING_STILL_WORKING_AT_MS);

        // Drive the timeout transition.
        slot.timeoutTimer = setTimeout(() => {
            const s = slot.state();
            if (s.seq === seq && (s.phase === 'loading' || s.phase === 'still-working')) {
                this.pending.get(key)?.subscription.unsubscribe();
                this.pending.delete(key);
                this.fail(key, seq, { kind: 'timeout', status: 0, message: 'request timed out' });
                proxy$.error(new Error('loading timeout'));
            }
        }, LOADING_TIMEOUT_AT_MS);

        // If we are already offline at start, transition into the offline phase soon.
        if (typeof navigator !== 'undefined' && navigator.onLine === false) {
            slot.offlineTimer = setTimeout(() => {
                const s = slot.state();
                if (s.seq === seq && (s.phase === 'loading' || s.phase === 'still-working')) {
                    this.pending.get(key)?.subscription.unsubscribe();
                    this.pending.delete(key);
                    this.transitionToOffline(key, seq);
                }
            }, LOADING_OFFLINE_REVEAL_MS);
        }

        const subscription: Subscription = source$.subscribe({
            next: (value) => {
                if (slot.state().seq !== seq) {
                    return; // stale response
                }
                this.clearTimers(key);
                slot.state.set({
                    routeKey: key,
                    phase: 'loaded',
                    seq,
                    startedAt: null,
                    lastError: null,
                });
                this.pending.delete(key);
                proxy$.next(value);
                proxy$.complete();
            },
            error: (err: unknown) => {
                if (slot.state().seq !== seq) {
                    return; // stale error
                }
                this.clearTimers(key);
                this.fail(key, seq, this.toError(err));
                this.pending.delete(key);
                proxy$.error(err);
            },
        });

        this.pending.set(key, {
            routeKey: key,
            seq,
            kind: 'critical',
            startedAt: Date.now(),
            subscription,
        });

        return proxy$.asObservable();
    }

    /**
     * Subscribe to source$ as an *optional* request — does not affect the
     * visible loading phase or trigger phase transitions.
     */
    startOptional<T>(_route: RouteRef, source$: Observable<T>): Observable<T> {
        return source$;
    }

    /** Re-run the most recent critical load for the given route. */
    retry(route: RouteRef): void {
        const key = this.toKey(route);
        const slot = this.slots.get(key);
        if (!slot || !slot.lastSource) return;
        const phase = slot.state().phase;
        if (phase !== 'error' && phase !== 'offline') return;
        this.startCritical(key, slot.lastSource).subscribe({
            // Swallow — the original caller's subscription is already gone; the state signal
            // is what consumers re-bind on. Errors are surfaced through the phase transition.
            next: () => {},
            error: () => {},
        });
    }

    /** Read the current state of a route as a signal. */
    state(route: RouteRef): Signal<TabLoadingState> {
        return this.slot(this.toKey(route)).state;
    }

    /** Read just the current phase as a signal. */
    phase(route: RouteRef): Signal<LoadingPhase> {
        const slot = this.slot(this.toKey(route));
        return computed(() => slot.state().phase);
    }

    /** Reset a route's state to idle (cancels any in-flight request). */
    reset(route: RouteRef): void {
        const key = this.toKey(route);
        this.pending.get(key)?.subscription.unsubscribe();
        this.pending.delete(key);
        this.clearTimers(key);
        const slot = this.slot(key);
        slot.lastSource = null;
        slot.state.set({ routeKey: key, ...IDLE });
    }

    private slot(key: string): InternalSlot {
        let s = this.slots.get(key);
        if (!s) {
            s = {
                state: signal<TabLoadingState>({ routeKey: key, ...IDLE }),
                stillWorkingTimer: null,
                timeoutTimer: null,
                offlineTimer: null,
                lastSource: null,
            };
            this.slots.set(key, s);
        }
        return s;
    }

    private clearTimers(key: string): void {
        const slot = this.slots.get(key);
        if (!slot) return;
        if (slot.stillWorkingTimer != null) { clearTimeout(slot.stillWorkingTimer); slot.stillWorkingTimer = null; }
        if (slot.timeoutTimer != null) { clearTimeout(slot.timeoutTimer); slot.timeoutTimer = null; }
        if (slot.offlineTimer != null) { clearTimeout(slot.offlineTimer); slot.offlineTimer = null; }
    }

    private fail(key: string, seq: number, err: TabLoadingError): void {
        const slot = this.slots.get(key);
        if (!slot) return;
        const startedAt = slot.state().startedAt ?? Date.now();
        slot.state.set({
            routeKey: key,
            phase: 'error',
            seq,
            startedAt: null,
            lastError: err,
        });
        this.logFailure(key, 'error', startedAt, err);
    }

    private transitionToOffline(key: string, seq: number): void {
        const slot = this.slots.get(key);
        if (!slot) return;
        const startedAt = slot.state().startedAt ?? Date.now();
        const err: TabLoadingError = { kind: 'offline', status: 0, message: 'offline' };
        slot.state.set({
            routeKey: key,
            phase: 'offline',
            seq,
            startedAt: null,
            lastError: err,
        });
        this.logFailure(key, 'offline', startedAt, err);
    }

    private onNetworkChange(): void {
        if (typeof navigator === 'undefined') return;

        if (!navigator.onLine) {
            // Going offline — schedule the offline transition for any in-flight critical loads.
            for (const [key, slot] of this.slots) {
                const s = slot.state();
                if (s.phase !== 'loading' && s.phase !== 'still-working') continue;
                if (slot.offlineTimer != null) continue;
                const capturedSeq = s.seq;
                slot.offlineTimer = setTimeout(() => {
                    const cur = slot.state();
                    if (cur.seq === capturedSeq && (cur.phase === 'loading' || cur.phase === 'still-working')) {
                        this.pending.get(key)?.subscription.unsubscribe();
                        this.pending.delete(key);
                        this.clearTimers(key);
                        this.transitionToOffline(key, capturedSeq);
                    }
                }, LOADING_OFFLINE_REVEAL_MS);
            }
            return;
        }

        // Back online — auto-retry any route currently in the offline phase.
        for (const [key, slot] of this.slots) {
            if (slot.state().phase === 'offline' && slot.lastSource) {
                this.retry(key);
            }
        }
    }

    private logFailure(routeKey: string, phase: 'error' | 'offline', startedAt: number, err: TabLoadingError): void {
        const elapsedMs = Math.max(0, Date.now() - startedAt);
        // Failure-event logging contract: see contracts/loading-shell.contract.md §1.
        // eslint-disable-next-line no-console
        console.error('[loading]', {
            route: routeKey,
            phase,
            elapsedMs,
            kind: err.kind,
            status: err.status,
            message: err.message,
        });
    }

    private toKey(route: RouteRef): string {
        if (typeof route === 'string') {
            return this.normalize(route);
        }
        return this.normalize(this.router.url);
    }

    private normalize(url: string): string {
        const noQuery = url.split('?')[0].split('#')[0];
        return noQuery.length > 1 && noQuery.endsWith('/') ? noQuery.slice(0, -1) : noQuery;
    }

    private toError(err: unknown): TabLoadingError {
        const e = err as { status?: number; message?: string };
        const status = typeof e?.status === 'number' ? e.status : 0;
        const message = typeof e?.message === 'string' ? e.message : String(err ?? 'unknown error');
        const kind: TabLoadingError['kind'] = status === 0 ? 'network' : 'server';
        return { kind, status, message };
    }
}
