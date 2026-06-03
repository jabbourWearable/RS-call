import { Injectable, OnDestroy, Signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { BehaviorSubject, Observable, Subject, combineLatest, distinctUntilChanged, filter, map, pairwise, take, takeUntil } from 'rxjs';
import { LeadManagementService } from '../services/lead-management/lead-management.service';
import { PageVisibilityService } from '../services/browser/page-visibility.service';
import { AuthService } from '../services/auth/auth.service';
import { TabFlashService } from '../services/browser/tab-flash.service';
import { TwilioVoiceService } from './twilio-voice.service';
import { RollStats } from './lead-management.models';

/**
 * RollService — orchestrator for the Auto-Dialer (Roll) feature.
 *
 * Responsibilities:
 *  - Start / stop a roll via backend
 *  - Initialize / destroy Twilio Device through TwilioVoiceService
 *  - Poll roll status every N seconds while active
 *  - Expose reactive state (rollStats$, isActive$, error$, currentLeadChanged$)
 *  - Detect natural roll completion (backend returns roll_active: false)
 *  - Clean up everything on destroy or campaign switch
 *  - Optimistic hangup: UI transitions immediately on click, rolls back on failure
 */
@Injectable({ providedIn: 'root' })
export class RollService implements OnDestroy {

    // ── Configuration ────────────────────────────────────────────────────────
    private readonly POLL_INTERVAL = 9000; // 9 seconds — see specs/015-polling-optimizations
    private readonly OPTIMISTIC_ROLLBACK_MS = 8000; // see specs/029-hangup-optimistic-ui

    // ── Internal state ───────────────────────────────────────────────────────
    private pollTimer: ReturnType<typeof setInterval> | null = null;
    private activeCampaignId: string | null = null;
    private lastLeadId: string | null = null;
    private consecutivePollFailures = 0;
    private callEndRetryTimer: ReturnType<typeof setTimeout> | null = null;
    private callEndRetryCount = 0;
    // Fast-poll burst after a call ends. Tightened from 3×1200ms so a poll
    // lands within ~0.5s of the backend committing the next call — the agent
    // hears the next lead ring almost immediately, and the screen now keeps up.
    // Same overall ~3s window, just finer-grained. The burst still stops early
    // once the backend reports paused or the roll goes inactive.
    private readonly CALL_END_RETRY_MAX = 6;
    private readonly CALL_END_RETRY_INTERVAL_MS = 500;
    private readonly destroy$ = new Subject<void>();

    // ── Optimistic hangup state ──────────────────────────────────────────────
    private readonly _isEndingOptimistically$ = new BehaviorSubject<boolean>(false);
    private readonly _optimisticRollback$ = new Subject<void>();
    private _optimisticCallId: string | null = null;
    private _rollbackTimer: ReturnType<typeof setTimeout> | null = null;

    // ── Public observables ───────────────────────────────────────────────────
    private readonly _isActive$ = new BehaviorSubject<boolean>(false);
    private readonly _isPaused$ = new BehaviorSubject<boolean>(false);
    private readonly _rollStats$ = new BehaviorSubject<RollStats | null>(null);
    private readonly _error$ = new BehaviorSubject<string>('');
    private readonly _currentLeadChanged$ = new Subject<string>(); // emits lead_id

    readonly isActive$: Observable<boolean> = this._isActive$.asObservable();
    /** Emits true when roll is paused awaiting agent status confirmation */
    readonly isPaused$: Observable<boolean> = this._isPaused$.asObservable();
    readonly rollStats$: Observable<RollStats | null> = this._rollStats$.asObservable();
    readonly error$: Observable<string> = this._error$.asObservable();
    /** Fires when the roll pauses on a new lead (different lead_id from last) */
    readonly currentLeadChanged$: Observable<string> = this._currentLeadChanged$.asObservable();
    /** True while an optimistic hangup is in-flight (UI forced to ended state). */
    readonly isEndingOptimistically$: Observable<boolean> = this._isEndingOptimistically$.asObservable();
    /** Fires when an optimistic hangup must be rolled back (error or timeout). */
    readonly optimisticRollback$: Observable<void> = this._optimisticRollback$.asObservable();

    /**
     * True from the moment a roll is started until the first roll-status response
     * arrives. Drives the loading skeleton in the roll panel.
     */
    readonly isRollStarting: Signal<boolean> = toSignal(
        combineLatest([this._isActive$, this._rollStats$]).pipe(
            map(([active, stats]) => active && stats === null)
        ),
        { initialValue: false }
    );

    // ── Getters for synchronous checks ───────────────────────────────────
    get isActive(): boolean { return this._isActive$.getValue(); }
    get rollStats(): RollStats | null { return this._rollStats$.getValue(); }
    get isEndingOptimistically(): boolean { return this._isEndingOptimistically$.getValue(); }

    /** Clear the current error message */
    clearError(): void {
        this._error$.next('');
    }

    constructor(
        private lmService: LeadManagementService,
        private twilioService: TwilioVoiceService,
        private pageVisibility: PageVisibilityService,
        private tabFlash: TabFlashService,
        private auth: AuthService,
    ) {
        // When auth dies (refresh 401) wipe local roll state and stop the timer
        // so the 9s poll doesn't keep hitting an endpoint that can only 401.
        this.auth.signedOut$
            .pipe(takeUntil(this.destroy$))
            .subscribe(() => this.resetAll());

        // Flash the tab title/favicon when a call connects while the tab is hidden.
        // Stops automatically when the tab becomes visible again or the call ends.
        combineLatest([this.twilioService.incoming$, this.pageVisibility.visible$])
            .pipe(
                map(([call, visible]) => call !== null && !visible),
                distinctUntilChanged(),
                takeUntil(this.destroy$),
            )
            .subscribe(shouldFlash => {
                if (shouldFlash) {
                    this.tabFlash.start();
                } else {
                    this.tabFlash.stop();
                }
            });

        // Instant update on call end: fire an immediate roll-status poll the moment the
        // Twilio call disconnects (incoming$ non-null → null edge), so the roll screen
        // advances within ~1 second instead of waiting for the 9-second fallback timer.
        // pairwise() detects only the genuine Call → null transition; null → null
        // republishes from hangup()/destroy() are filtered out.
        this.twilioService.incoming$
            .pipe(
                pairwise(),
                filter(([prev, curr]) => prev !== null && curr === null),
                takeUntil(this.destroy$),
            )
            .subscribe(() => this.onCallEnded());
    }

    // ── Sync state from server (called on page load / campaign switch) ────────

    /**
     * Polls the server once for the current roll state.
     * If a roll is already active (e.g. after a page refresh), re-attaches
     * local state and resumes polling — prevents spurious "already active" errors.
     */
    syncState(campaignId: string): void {
        this.lmService.getRollStatus(campaignId)
            .pipe(take(1))
            .subscribe({
                next: async (res) => {
                    if (!res.roll_active) return;

                    // Roll is active on the server — re-attach
                    this.activeCampaignId = campaignId;
                    this._isActive$.next(true);
                    this._isPaused$.next(res.roll_paused);

                    // Re-initialize Twilio so incoming conference legs can connect
                    try { await this.twilioService.initialize(); } catch { /* best-effort */ }

                    this.startPolling();
                },
                error: () => { /* non-critical — ignore */ },
            });
    }

    // ── Start Roll ───────────────────────────────────────────────────────────

    /**
     * Start an auto-dialer roll for the given campaign.
     * Flow (matching backend docs):
     *   1. Initialize Twilio Device (fetch token + register) — agent must be connected first
     *   2. Call backend start-roll — backend starts dialing leads
     *   3. Start polling roll status
     */
    async startRoll(campaignId: string): Promise<void> {
        if (this._isActive$.getValue()) return; // already running

        this._error$.next('');
        this.activeCampaignId = campaignId;

        // Step 1: Initialize Twilio Device FIRST — the backend needs the agent
        //         to be registered before it can bridge calls.
        try {
            await this.twilioService.initialize();
        } catch (err) {
            this._error$.next('LEAD_MANAGEMENT.ROLL_ERROR_TWILIO_INIT');
            this.activeCampaignId = null;
            return;
        }

        // Step 2: Now tell the backend to start the roll
        this.lmService.startRoll(campaignId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    // Backend returns status: 'started' or 'stopped'
                    // 'stopped' = no leads available to call
                    if (res.status === 'stopped') {
                        this._error$.next('LEAD_MANAGEMENT.ROLL_ERROR_NO_LEADS');
                        this._isActive$.next(false);
                        this.twilioService.destroy();
                        this.activeCampaignId = null;
                        return;
                    }

                    this._isActive$.next(true);
                    this.startPolling();
                },
                error: (err) => {
                    const detail = err?.error?.detail ?? '';

                    // Free plan exhausted its 50-minute trial (feature 032).
                    if (err?.status === 403 && detail?.code === 'FREE_PLAN_LIMIT_REACHED') {
                        this._error$.next('BILLING.FREE_LIMIT_REACHED_BODY');
                        this._isActive$.next(false);
                        this.twilioService.destroy();
                        this.activeCampaignId = null;
                        return;
                    }

                    // Backend says roll is already active (stale state from prev session)
                    // → re-attach to it instead of showing an error
                    if (err?.status === 400 && typeof detail === 'string' && detail.includes('already active')) {
                        this._isActive$.next(true);
                        this.startPolling();
                        return;
                    }

                    this._error$.next('LEAD_MANAGEMENT.ROLL_ERROR_START_FAILED');
                    this._isActive$.next(false);
                    // Twilio was initialized but roll failed — clean up
                    this.twilioService.destroy();
                    this.activeCampaignId = null;
                },
            });
    }

    // ── Stop Roll ────────────────────────────────────────────────────────────

    /**
     * Stop the active roll.
     * 1. Call backend stop-roll
     * 2. Hangup + destroy Twilio Device
     * 3. Stop polling
     * 4. Reset all state
     */
    stopRoll(campaignId?: string): void {
        const cid = campaignId ?? this.activeCampaignId;
        if (!cid) return;

        this.lmService.stopRoll(cid)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: () => this.resetAll(),
                error: () => {
                    // Even if the backend call fails, clean up locally
                    this.resetAll();
                },
            });
    }

    // ── Cleanup (no backend call) ────────────────────────────────────────────

    /**
     * Clean up local state without calling the backend stop-roll.
     * Used when the component is destroyed or the user switches campaigns.
     * If a roll was active, it also calls stop-roll on the backend.
     */
    cleanup(): void {
        if (this._isActive$.getValue() && this.activeCampaignId) {
            // Fire-and-forget stop-roll to the backend
            this.lmService.stopRoll(this.activeCampaignId).subscribe();
        }
        this.resetAll();
    }

    // ── Polling ──────────────────────────────────────────────────────────────

    private startPolling(): void {
        this.stopPolling(); // safety — clear any existing timer
        this.pollRollStatus(/* immediate */ true); // immediate first poll, bypass visibility gate
        this.pollTimer = setInterval(() => {
            this.pollRollStatus();
        }, this.POLL_INTERVAL);

        // Resume promptly when the user returns to the tab while a roll is active.
        this.pageVisibility.becameVisible$
            .pipe(takeUntil(this.destroy$))
            .subscribe(() => this.pollRollStatus(/* immediate */ true));
    }

    private stopPolling(): void {
        if (this.pollTimer) {
            clearInterval(this.pollTimer);
            this.pollTimer = null;
        }
    }

    private pollRollStatus(immediate = false): void {
        if (!this.activeCampaignId) return;
        // Skip recurring ticks while the tab is hidden; immediate calls
        // (initial start + on-visibility-return) always fire.
        if (!immediate && !this.pageVisibility.isVisible()) return;

        this.lmService.getRollStatus(this.activeCampaignId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    if (!res.roll_active) {
                        // Roll finished naturally (all leads called)
                        this.resetAll();
                        return;
                    }

                    const stats: RollStats = {
                        isActive: res.roll_active,
                        isPaused: res.roll_paused,
                        pauseReason: res.pause_reason ?? null,
                        callsMade: res.calls_made,
                        callsAnswered: res.calls_answered,
                        callsNoAnswer: res.calls_no_answer,
                        leadsRemaining: res.leads_remaining,
                        currentCallId: res.current_call_id ?? null,
                        currentLead: res.current_lead
                            ? {
                                leadId: res.current_lead.lead_id,
                                name: res.current_lead.name,
                                phoneNumber: res.current_lead.phone_number,
                                callStatus: res.current_lead.call_status ?? null,
                            }
                            : null,
                    };

                    this.consecutivePollFailures = 0;
                    this._rollStats$.next(stats);
                    this._isPaused$.next(res.roll_paused);

                    // First-wins confirmation: if an optimistic hangup is in-flight
                    // and the poll shows the call is no longer the current call,
                    // treat it as server-confirmed (research R3, T007).
                    if (this.isEndingOptimistically && this._optimisticCallId !== null) {
                        if (stats.currentCallId !== this._optimisticCallId) {
                            this.confirmOptimisticHangup(this._optimisticCallId);
                        }
                    }

                    // Emit lead change whenever the roll moves to a new lead (paused or mid-call)
                    if (res.current_lead && res.current_lead.lead_id !== this.lastLeadId) {
                        this.lastLeadId = res.current_lead.lead_id;
                        this._currentLeadChanged$.next(res.current_lead.lead_id);
                    }
                },
                error: () => {
                    // Require two consecutive failures before tearing down — a single transient
                    // error (e.g. momentary network blip on tab return) must not stop the roll.
                    this.consecutivePollFailures++;
                    if (this.consecutivePollFailures < 2) return;

                    this._error$.next('LEAD_MANAGEMENT.ROLL_ERROR_CONNECTION_LOST');
                    // Stop backend roll so it doesn't stay stuck as "active"
                    if (this.activeCampaignId) {
                        this.lmService.stopRoll(this.activeCampaignId).subscribe();
                    }
                    this.resetAll();
                },
            });
    }

    // ── Call-end instant update ──────────────────────────────────────────────

    /**
     * Called the moment the Twilio call disconnects (incoming$ non-null → null).
     * Fires an immediate poll so the screen updates within ~1 second (US1).
     * Schedules a bounded fast-retry burst in case the first poll races ahead
     * of the backend's Twilio status-callback webhook (US2).
     */
    private onCallEnded(): void {
        if (!this.isActive || !this.activeCampaignId) return;
        this.clearCallEndRetry();
        this.pollRollStatus(/* immediate */ true);
        this.scheduleCallEndRetry();
    }

    private scheduleCallEndRetry(): void {
        if (this.callEndRetryCount >= this.CALL_END_RETRY_MAX) return;
        this.callEndRetryTimer = setTimeout(() => {
            this.callEndRetryTimer = null;
            if (!this.isActive || !this.activeCampaignId) return;
            if (this._isPaused$.getValue()) return; // backend caught up — stop retrying
            this.callEndRetryCount++;
            this.pollRollStatus(/* immediate */ true);
            this.scheduleCallEndRetry();
        }, this.CALL_END_RETRY_INTERVAL_MS);
    }

    private clearCallEndRetry(): void {
        if (this.callEndRetryTimer) {
            clearTimeout(this.callEndRetryTimer);
            this.callEndRetryTimer = null;
        }
        this.callEndRetryCount = 0;
    }

    // ── Private helpers ──────────────────────────────────────────────────────

    private resetAll(): void {
        // Mark inactive first so any call-end retry or spurious incoming$ null-edge
        // fired by hangup() below sees isActive = false and exits immediately.
        this._isActive$.next(false);
        this.clearCallEndRetry();
        this.clearOptimisticHangup();
        this.stopPolling();
        this.tabFlash.stop();
        this.twilioService.hangup();
        this.twilioService.destroy();
        this._isPaused$.next(false);
        this._rollStats$.next(null);
        this.activeCampaignId = null;
        this.lastLeadId = null;
        this.consecutivePollFailures = 0;
    }

    // ── Optimistic hangup ────────────────────────────────────────────────────

    /**
     * Begin an optimistic hangup for the given call.
     * Sets the ended visual immediately (≤100ms) and fires the backend request
     * in the background. Rolls back on failure or after OPTIMISTIC_ROLLBACK_MS.
     * Single-flight: re-entrant calls while ending are no-ops (FR-002 / SC-004).
     */
    beginOptimisticHangup(callId: string | null): void {
        if (this.isEndingOptimistically) return; // single-flight guard (T020)
        if (!callId) return; // nothing to hang up server-side

        this._optimisticCallId = callId;
        this._isEndingOptimistically$.next(true);

        // Arm the 8s safety rollback timer (research R4).
        this._rollbackTimer = setTimeout(() => {
            this._rollbackTimer = null;
            this.rollbackOptimisticHangup(callId);
        }, this.OPTIMISTIC_ROLLBACK_MS);

        // Fire the backend hangup in the background.
        this.lmService.hangupCall(callId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: () => this.confirmOptimisticHangup(callId),
                error: () => this.rollbackOptimisticHangup(callId),
            });
    }

    private confirmOptimisticHangup(callId: string | null): void {
        if (callId !== this._optimisticCallId) return; // stale-guard
        this.clearOptimisticHangup();
    }

    private rollbackOptimisticHangup(callId: string | null): void {
        if (callId !== this._optimisticCallId) return; // stale-guard
        if (!this.isEndingOptimistically) return; // already cleared
        this.clearOptimisticHangup();
        this._optimisticRollback$.next();
    }

    private clearOptimisticHangup(): void {
        if (this._rollbackTimer) {
            clearTimeout(this._rollbackTimer);
            this._rollbackTimer = null;
        }
        this._optimisticCallId = null;
        this._isEndingOptimistically$.next(false);
    }

    // ── Angular lifecycle ────────────────────────────────────────────────────

    ngOnDestroy(): void {
        this.cleanup();
        this.destroy$.next();
        this.destroy$.complete();
    }
}
