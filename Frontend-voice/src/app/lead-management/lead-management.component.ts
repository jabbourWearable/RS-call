import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { TranslateModule } from '@ngx-translate/core';
import { filter, forkJoin, Subject, Subscription, takeUntil, timer } from 'rxjs';
import { LeadListComponent } from './lead-list/lead-list.component';
import { LeadTimelineComponent } from './lead-timeline/lead-timeline.component';
import { LeadDetailComponent } from './lead-detail/lead-detail.component';
import { LiveEventsService } from '../services/live-events/live-events.service';
import { LiveCallEvent } from '../services/live-events/live-events.models';

import {
    CampaignOption,
    CallStatusInfo,
    LeadManagementItem,
    PerformanceStats,
    Representative,
    RollStats,
    TimelineEvent,
    mapApiEventsToUi,
} from './lead-management.models';

import { LeadManagementService } from '../services/lead-management/lead-management.service';
import { LeadService } from '../services/leads/lead.service';
import { CampaignService } from '../services/campaigns/campaign.service';
import { RollService } from './roll.service';
import { TwilioVoiceService } from './twilio-voice.service';
import { OrgUser, FullTimelineResponse } from '../services/lead-management/lead-management-api.models';
import { DataCacheService } from '../services/data-cache/data-cache.service';
import { ToastService } from '../common/toast/toast.service';
import { ToastComponent } from '../common/toast/toast.component';

// Stored user_id after login (set by auth service / interceptor)
function getStoredUserId(): string {
    return localStorage.getItem('user_id') ?? '';
}

const LS_LAST_CAMPAIGN_KEY = 'lm_last_campaign_id';
const LS_LAST_LEAD_KEY     = 'lm_last_lead_id';

@Component({
    selector: 'app-lead-management',
    standalone: true,
    imports: [
        CommonModule,
        TranslateModule,
        LeadListComponent,
        LeadTimelineComponent,
        LeadDetailComponent,
        ToastComponent,
    ],
    templateUrl: './lead-management.component.html',
    styleUrls: ['./lead-management.component.scss'],
})
export class LeadManagementComponent implements OnInit, OnDestroy {

    private static readonly INIT_CACHE_KEY = 'lm:initial-data';
    private static readonly INIT_CACHE_TTL_MS = 5 * 60 * 1000;

    // ── Data ─────────────────────────────────────────────────────────────────
    campaigns: CampaignOption[] = [];
    allLeads: LeadManagementItem[] = [];
    filteredLeads: LeadManagementItem[] = [];
    representatives: Representative[] = [];
    performance: PerformanceStats | null = null;

    // ── Selection state ──────────────────────────────────────────────────────
    selectedCampaignId = '';
    selectedLead: LeadManagementItem | null = null;
    timelineEvents: TimelineEvent[] = [];
    callStatus: CallStatusInfo | null = null;
    activeCallId: string | null = null;

    /**
     * Live processing status surfaced to the lead-timeline as a small
     * non-disruptive pill — set from SSE events on the per-org channel.
     * Tracked per call_id so concurrent calls don't clobber each other; the
     * timeline derives a single visible status from this map.
     */
    liveCallStatus: Record<string, 'transcribing' | 'summarizing'> = {};

    /** Maps call_id → lead_id so the pill only shows on the matching lead's timeline. */
    private callLeadMap: Record<string, string> = {};

    // Backstop poller: fires every 30s (up to 4×) when the pill is showing, in
    // case SSE was dead and the summary arrived without triggering a reload.
    private backstopCount = 0;
    private readonly BACKSTOP_MAX = 4;
    private readonly BACKSTOP_INTERVAL_MS = 30_000;
    private backstopSub?: Subscription;
    private visibilityHandler?: () => void;

    /** True while any call in the user's org is mid-transcribe or mid-summarize. */
    get liveProcessingActive(): boolean {
        return Object.keys(this.liveCallStatus).length > 0;
    }

    /** 'summarizing' takes precedence — it's the later phase.
     *  Only considers calls attributed to the currently-selected lead (T019/T020). */
    get liveProcessingPhase(): 'transcribing' | 'summarizing' | null {
        const selectedLeadId = this.selectedLead?.lead_id;
        const values = Object.entries(this.liveCallStatus)
            .filter(([callId]) => {
                const mapped = this.callLeadMap[callId];
                return !mapped || !selectedLeadId || mapped === selectedLeadId;
            })
            .map(([, phase]) => phase);
        if (values.includes('summarizing')) return 'summarizing';
        if (values.includes('transcribing')) return 'transcribing';
        return null;
    }

    // ── Loading / error ──────────────────────────────────────────────────────
    isLoadingLeads   = false;
    isLoadingTimeline = false;
    isSubmittingComment = false;
    isSubmittingStatus  = false;
    leadsError    = '';
    timelineError = '';

    // ── Mobile drawer ──────────────────────────────────────────────────────
    showMobileDrawer = false;

    // ── Roll state ─────────────────────────────────────────────────────────
    isRollActive = false;
    rollStats: RollStats | null = null;
    rollError = '';

    // ── Status gate (server-driven via roll_paused) ──────────────────────────
    statusGateActive = false;
    rollProceedError = '';
    statusSaveError = '';

    // ── Forced-status reminder (feature 026-force-status-update) ──────────────
    // Flickers a reminder banner after 20s of inaction on the paused lead.
    readonly statusReminderDelayMs = 20_000;
    showStatusReminder = false;
    private reminderSub?: Subscription;

    private readonly destroy$ = new Subject<void>();

    constructor(
        private lmService: LeadManagementService,
        private leadService: LeadService,
        private campaignService: CampaignService,
        public rollService: RollService,
        public twilioService: TwilioVoiceService,
        private liveEvents: LiveEventsService,
        private dataCache: DataCacheService,
        private toast: ToastService,
    ) {}

    ngOnInit(): void {
        this.loadInitialData();
        this.subscribeToRoll();
        this.subscribeToLiveEvents();
    }

    /**
     * Live updates from the per-org SSE channel.
     *
     *   transcription.started / .completed → mark this call_id as
     *     'transcribing' so the timeline shows a pill on the matching
     *     call_ended event.
     *   summary.started → flip the pill to 'summarizing'.
     *   summary.completed → clear the pill AND silently refresh the timeline
     *     so the final AI summary event appears in place.
     *
     * Silent refresh = no isLoadingTimeline flip, so the timeline does not
     * blank out under a spinner overlay.
     */
    private subscribeToLiveEvents(): void {
        this.liveEvents.events$
            .pipe(
                filter((ev): ev is LiveCallEvent => ev.type.startsWith('call.')),
                takeUntil(this.destroy$),
            )
            .subscribe((ev) => {
                const callId = (ev as { call_id?: string }).call_id;
                if (!callId) return;

                const eventLeadId = (ev as { lead_id?: string | null }).lead_id ?? null;
                if (eventLeadId && !this.callLeadMap[callId]) {
                    this.callLeadMap = { ...this.callLeadMap, [callId]: eventLeadId };
                }

                switch (ev.type) {
                    case 'call.transcription.started':
                        // beginAiProcessingFor covers: liveCallStatus + callLeadMap +
                        // optimistic entry + backstop. This fires for both SSE-first
                        // scenarios (page open when another session hangs up) and as a
                        // no-op double-call when the hangup handler already ran.
                        this.beginAiProcessingFor(callId);
                        break;
                    case 'call.transcription.completed':
                        this.liveCallStatus = { ...this.liveCallStatus, [callId]: 'transcribing' };
                        break;
                    case 'call.summary.started':
                        this.liveCallStatus = { ...this.liveCallStatus, [callId]: 'summarizing' };
                        break;
                    case 'call.summary.completed': {
                        const nextStatus = { ...this.liveCallStatus };
                        delete nextStatus[callId];
                        this.liveCallStatus = nextStatus;
                        const nextMap = { ...this.callLeadMap };
                        delete nextMap[callId];
                        this.callLeadMap = nextMap;
                        // SSE delivered the completion — backstop is no longer needed.
                        this.stopAiBackstop();
                        const matchesOpen = !eventLeadId
                            ? !!this.selectedLead
                            : this.selectedLead?.lead_id === eventLeadId;
                        if (matchesOpen && this.selectedLead) {
                            this.loadTimeline(this.selectedLead.lead_id, { silent: true });
                        }
                        break;
                    }
                }
            });
    }

    ngOnDestroy(): void {
        this.rollService.cleanup();
        this.stopAiBackstop();
        this.destroy$.next();
        this.destroy$.complete();
    }

    // ── Roll subscriptions ────────────────────────────────────────────────

    private subscribeToRoll(): void {
        this.rollService.isActive$
            .pipe(takeUntil(this.destroy$))
            .subscribe(active => {
                this.isRollActive = active;
                if (!active) {
                    this.statusGateActive = false;
                    this.rollProceedError = '';
                    this.clearStatusReminder();
                }
            });

        this.rollService.isPaused$
            .pipe(takeUntil(this.destroy$))
            .subscribe(paused => {
                // Arm the 20s reminder only on the transition INTO paused — the
                // poller re-emits `true` every couple of seconds while paused,
                // and re-arming on each tick would prevent the timer from ever
                // firing. The gate goes false between leads, so this re-arms
                // per lead (FR-007).
                const enteringPause = paused && !this.statusGateActive;
                this.statusGateActive = paused;
                if (enteringPause) {
                    this.armStatusReminder();
                } else if (!paused) {
                    this.rollProceedError = '';
                    this.clearStatusReminder();
                }
            });

        this.rollService.rollStats$
            .pipe(takeUntil(this.destroy$))
            .subscribe(stats => this.rollStats = stats);

        this.rollService.error$
            .pipe(takeUntil(this.destroy$))
            .subscribe(err => this.rollError = err);

        // Auto-select the paused lead so the agent can update its status
        this.rollService.currentLeadChanged$
            .pipe(takeUntil(this.destroy$))
            .subscribe(leadId => {
                const lead = this.allLeads.find(l => l.lead_id === leadId);
                if (lead) {
                    this.onLeadSelected(lead);
                }
            });

        // Show a toast when the optimistic hangup rolls back (failure or timeout).
        this.rollService.optimisticRollback$
            .pipe(takeUntil(this.destroy$))
            .subscribe(() => this.toast.show('LEAD_MANAGEMENT.HANGUP_FAILED_TOAST'));
    }

    // ── Auto Dialer toggle ────────────────────────────────────────────────

    get rollCallActive(): boolean {
        // Optimistic override: force call-ended visual immediately on Hang Out click (T008).
        if (this.rollService.isEndingOptimistically) return false;
        const s = this.rollStats?.currentLead?.callStatus;
        return s === 'in_progress' || s === 'ringing' || s === 'initiated';
    }

    onAutoDialerClicked(): void {
        if (!this.selectedCampaignId) return;

        if (this.isRollActive) {
            this.rollService.stopRoll(this.selectedCampaignId);
        } else {
            this.rollService.startRoll(this.selectedCampaignId);
        }
    }

    // ── Bootstrap ────────────────────────────────────────────────────────────

    private loadInitialData(): void {
        const cached = this.dataCache.peek<{ campaigns: CampaignOption[]; representatives: Representative[] }>(
            LeadManagementComponent.INIT_CACHE_KEY,
            LeadManagementComponent.INIT_CACHE_TTL_MS,
        );

        if (cached) {
            this.applyInitialData(cached.value.campaigns, cached.value.representatives);
            if (!cached.fresh) { this.revalidateInitialData(); }
            return;
        }

        this.fetchInitialData();
    }

    private applyInitialData(campaigns: CampaignOption[], representatives: Representative[]): void {
        this.campaigns = campaigns;
        this.representatives = representatives;

        if (campaigns.length > 0) {
            // Restore the last campaign the user was viewing if it still
            // exists and is still active; otherwise fall back to the
            // first campaign and drop the stale entry.
            const persistedCampaignId = this.loadPersistedCampaign();
            const stillExists = persistedCampaignId
                && campaigns.some(c => c.campaign_id === persistedCampaignId);
            if (stillExists) {
                this.selectedCampaignId = persistedCampaignId;
            } else {
                if (persistedCampaignId) {
                    this.clearPersistedCampaign();
                    this.clearPersistedLead();
                }
                this.selectedCampaignId = campaigns[0].campaign_id;
            }
            this.loadLeads(this.selectedCampaignId);
            this.loadPerformance(this.selectedCampaignId);
            this.rollService.syncState(this.selectedCampaignId);
        }
    }

    private fetchInitialData(): void {
        forkJoin({
            campaigns: this.campaignService.list(),
            users: this.lmService.getOrgUsers(),
        })
        .pipe(takeUntil(this.destroy$))
        .subscribe({
            next: ({ campaigns, users }) => {
                const campaignOptions = campaigns
                    .filter(c => c.status === 'active')
                    .map(c => ({
                        campaign_id: c.campaign_id,
                        name: c.name,
                        max_calls_to_unanswered_lead: c.settings?.max_calls_to_unanswered_lead ?? 3,
                    }));
                const representatives = this.mapUsersToRepresentatives(users);
                this.dataCache.set(
                    LeadManagementComponent.INIT_CACHE_KEY,
                    { campaigns: campaignOptions, representatives },
                    LeadManagementComponent.INIT_CACHE_TTL_MS,
                );
                this.applyInitialData(campaignOptions, representatives);
            },
            error: () => {
                this.leadsError = 'Failed to load campaigns.';
            },
        });
    }

    private revalidateInitialData(): void {
        forkJoin({
            campaigns: this.campaignService.list(),
            users: this.lmService.getOrgUsers(),
        })
        .pipe(takeUntil(this.destroy$))
        .subscribe({
            next: ({ campaigns, users }) => {
                const campaignOptions = campaigns
                    .filter(c => c.status === 'active')
                    .map(c => ({
                        campaign_id: c.campaign_id,
                        name: c.name,
                        max_calls_to_unanswered_lead: c.settings?.max_calls_to_unanswered_lead ?? 3,
                    }));
                const representatives = this.mapUsersToRepresentatives(users);
                this.dataCache.set(
                    LeadManagementComponent.INIT_CACHE_KEY,
                    { campaigns: campaignOptions, representatives },
                    LeadManagementComponent.INIT_CACHE_TTL_MS,
                );
                // Update silently — don't re-trigger lead/performance loads
                this.campaigns = campaignOptions;
                this.representatives = representatives;
            },
            error: () => { /* keep stale — silent */ },
        });
    }

    private loadLeads(campaignId: string): void {
        const cacheKey = `lm-leads:${campaignId}`;
        const TTL_MS = 15 * 60 * 1000;
        this.leadsError = '';

        const cached = this.dataCache.get<LeadManagementItem[]>(cacheKey, TTL_MS);
        if (cached) {
            this.allLeads = cached;
            this.filterLeadsByCampaign();
            this.restorePersistedLead();
        } else {
            this.isLoadingLeads = true;
        }

        // Always revalidate in background (stale-while-revalidate).
        this.leadService.listLeads(campaignId, { all: true })
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    const campaignName = this.campaigns.find(c => c.campaign_id === campaignId)?.name ?? '';
                    this.allLeads = res.items.map(l => this.mapLeadToItem(l, campaignId, campaignName));
                    this.dataCache.set(cacheKey, this.allLeads, TTL_MS);
                    this.filterLeadsByCampaign();
                    this.isLoadingLeads = false;
                    this.restorePersistedLead();
                },
                error: () => {
                    this.leadsError = 'Failed to load leads.';
                    this.isLoadingLeads = false;
                },
            });
    }

    private restorePersistedLead(): void {
        if (this.selectedLead) return;
        const persistedLeadId = this.loadPersistedLead();
        if (!persistedLeadId) return;
        const match = this.filteredLeads.find(l => l.lead_id === persistedLeadId);
        if (match) {
            this.onLeadSelected(match);
        } else {
            this.clearPersistedLead();
        }
    }

    private loadPerformance(campaignId: string): void {
        this.lmService.getCampaignStats(campaignId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (stats) => {
                    this.performance = {
                        todays_follow_up_calls:     stats.follow_up,
                        closed_deals:               stats.closed_deals,
                        calls_with_new_customers:   stats.answered,
                        total_managed_calls:        stats.total_leads,
                        total_time_in_calls:        0, // no endpoint yet
                    };
                },
                error: () => {
                    // Non-critical — leave performance null
                },
            });
    }

    private loadTimeline(leadId: string, options: { silent?: boolean } = {}): void {
        const cacheKey = `lm-timeline:${leadId}`;
        const TTL_MS = 15 * 60 * 1000;
        this.timelineError = '';

        const cached = this.dataCache.get<FullTimelineResponse>(cacheKey, TTL_MS);
        if (cached && !options.silent) {
            this.timelineEvents = mapApiEventsToUi([...cached.events].reverse());
            this.applyLeadSummary(cached.lead_summary);
        } else if (!options.silent) {
            this.isLoadingTimeline = true;
        }

        // Always revalidate in background (stale-while-revalidate).
        this.lmService.getFullTimeline(leadId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    this.dataCache.set(cacheKey, res, TTL_MS);
                    this.timelineEvents = mapApiEventsToUi([...res.events].reverse());
                    this.applyLeadSummary(res.lead_summary);
                    this.isLoadingTimeline = false;
                },
                error: () => {
                    this.timelineError = 'Failed to load timeline.';
                    this.isLoadingTimeline = false;
                },
            });
    }

    private applyLeadSummary(s: FullTimelineResponse['lead_summary']): void {
        if (this.selectedLead) {
            this.selectedLead = {
                ...this.selectedLead,
                name:           s.name ?? this.selectedLead.name,
                phone_number:   s.phone_number ?? this.selectedLead.phone_number,
                status: {
                    ...this.selectedLead.status,
                    current: s.current_status,
                },
                follow_up_date: s.follow_up_date,
                creation_note:  s.created_by ?? null,
                extra_data:     s.extra_data,
            };
        }
        this.callStatus = {
            status_label:   s.current_status,
            follow_up_date: s.follow_up_date
                ? new Date(s.follow_up_date).toLocaleDateString()
                : null,
            follow_up_time: s.follow_up_date
                ? new Date(s.follow_up_date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
                : null,
        };
    }

    // ── Campaign change ──────────────────────────────────────────────────────

    onCampaignChanged(campaignId: string): void {
        // If roll is active on old campaign, stop it first
        if (this.isRollActive) {
            this.rollService.cleanup();
        }
        // Clear any leftover roll error from previous campaign
        this.rollService.clearError();
        this.selectedCampaignId = campaignId;
        this.persistSelectedCampaign(campaignId);
        this.selectedLead = null;
        // Drop any persisted lead — it belonged to the previous campaign and
        // would never match the new campaign's leads on a future refresh.
        this.clearPersistedLead();
        this.timelineEvents = [];
        this.callStatus = null;
        this.statusGateActive = false;
        this.rollProceedError = '';
        this.loadLeads(campaignId);
        this.loadPerformance(campaignId);
        this.rollService.syncState(campaignId);
    }

    // ── Lead selection ───────────────────────────────────────────────────────

    onLeadSelected(lead: LeadManagementItem): void {
        this.selectedLead = lead;
        this.persistSelectedLead(lead.lead_id);
        this.showMobileDrawer = false;
        this.loadTimeline(lead.lead_id);
    }

    // ── Comment added ────────────────────────────────────────────────────────

    onCommentAdded(text: string): void {
        if (!this.selectedLead) return;
        this.isSubmittingComment = true;
        this.lmService.addComment(this.selectedLead.lead_id, text)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    const newEvent: TimelineEvent = {
                        id: res.comment_id,
                        type: 'comment',
                        timestamp: res.created_at,
                        agent_name: res.agent_name,
                        comment_text: res.content,
                    };
                    this.timelineEvents = [...this.timelineEvents, newEvent];
                    this.isSubmittingComment = false;
                },
                error: () => {
                    this.isSubmittingComment = false;
                },
            });
    }

    // ── Status change ────────────────────────────────────────────────────────

    onStatusPreview(status: string): void {
        if (!this.selectedLead) return;
        this.selectedLead = {
            ...this.selectedLead,
            status: { ...this.selectedLead.status, current: status },
        };
        if (this.callStatus) {
            this.callStatus = { ...this.callStatus, status_label: status };
        }
    }

    onStatusChanged(payload: {
        leadId: string;
        status: string;
        followUpDate?: string;
        meetingAt?: string;
        meetingEndAt?: string;
        meetingLocationType?: string;
        meetingLocationText?: string;
        representativeId?: string;
    }): void {
        if (!this.selectedLead) return;
        this.isSubmittingStatus = true;
        this.statusSaveError = '';
        const oldStatus = this.selectedLead.status.current;

        const body: any = {
            status: payload.status,
            follow_up_date: payload.followUpDate ?? null,
            meeting_at: payload.meetingAt ?? null,
            meeting_end_at: payload.meetingEndAt ?? null,
            meeting_location_type: payload.meetingLocationType ?? null,
            meeting_location_text: payload.meetingLocationText ?? null,
            // The "Representative" selector is the responsible agent (meeting_agent_id).
            meeting_agent_id: payload.representativeId ?? null,
        };

        this.lmService.updateStatus(this.selectedLead.campaign_id, payload.leadId, body)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    this.dataCache.delete('dashboard:overview');
                    // Update the lead in memory
                    if (this.selectedLead) {
                        this.selectedLead = {
                            ...this.selectedLead,
                            status: { ...this.selectedLead.status, current: res.new_status },
                            follow_up_date: res.follow_up_date,
                            meeting_at: body.meeting_at,
                            meeting_end_at: body.meeting_end_at,
                            meeting_location_type: body.meeting_location_type,
                            meeting_location_text: body.meeting_location_text,
                        };
                    }
                    // Sync in allLeads list
                    const idx = this.allLeads.findIndex(l => l.lead_id === payload.leadId);
                    if (idx !== -1) {
                        this.allLeads[idx] = { ...this.allLeads[idx], status: { ...this.allLeads[idx].status, current: res.new_status }, follow_up_date: res.follow_up_date, meeting_at: body.meeting_at, meeting_end_at: body.meeting_end_at, meeting_location_type: body.meeting_location_type, meeting_location_text: body.meeting_location_text };
                        this.allLeads = [...this.allLeads];
                        this.filterLeadsByCampaign();
                    }
                    // Prepend event to timeline
                    const events: TimelineEvent[] = [{
                        id: `ev-${Date.now()}`,
                        type: 'status_change',
                        timestamp: res.updated_at,
                        agent_name: this.representatives.find(r => r.is_me)?.name ?? null,
                        old_status: oldStatus,
                        new_status: res.new_status,
                    }];
                    if (res.follow_up_date) {
                        events.push({
                            id: `ev-${Date.now()}-fu`,
                            type: 'follow_up_scheduled',
                            timestamp: res.updated_at,
                            agent_name: this.representatives.find(r => r.is_me)?.name ?? null,
                            follow_up_date: res.follow_up_date,
                        });
                    }
                    this.timelineEvents = [...this.timelineEvents, ...events];
                    this.isSubmittingStatus = false;

                    // Proceed to next lead after status is confirmed
                    if (this.statusGateActive) {
                        this.onProceedRoll();
                    }
                },
                error: (err: any) => {
                    this.isSubmittingStatus = false;
                    this.statusSaveError = err?.error?.detail || 'LEAD_MANAGEMENT.STATUS_SAVE_ERROR';
                },
            });
    }

    // ── Status gate actions ───────────────────────────────────────────────────

    onProceedRoll(): void {
        if (!this.selectedCampaignId) return;
        this.rollProceedError = '';
        // The agent recorded a status — clear the reminder immediately rather
        // than waiting for the next poll to flip the gate off (FR-006).
        this.clearStatusReminder();
        this.lmService.proceedRoll(this.selectedCampaignId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                error: () => {
                    this.rollProceedError = 'ROLL.PROCEED_ERROR';
                },
            });
    }

    /** Arm the per-lead 20s reminder, cancelling any prior timer (FR-005, FR-007). */
    private armStatusReminder(): void {
        this.clearStatusReminder();
        this.reminderSub = timer(this.statusReminderDelayMs)
            .pipe(takeUntil(this.destroy$))
            .subscribe(() => (this.showStatusReminder = true));
    }

    /** Hide the reminder and cancel any pending timer (FR-006). */
    private clearStatusReminder(): void {
        this.showStatusReminder = false;
        this.reminderSub?.unsubscribe();
        this.reminderSub = undefined;
    }


    // ── Call initiated ───────────────────────────────────────────────────────

    async onCallInitiated(leadId: string): Promise<void> {
        if (!this.selectedLead) return;
        const campaignId = this.selectedLead.campaign_id;

        // Ensure Twilio device is initialized so the backend can bridge the call to us
        try {
            await this.twilioService.initialize();
        } catch (err) {
            console.error('[LeadManagement] Failed to initialize Twilio device for manual call', err);
            return;
        }

        this.lmService.startCall(leadId, campaignId)
            .pipe(takeUntil(this.destroy$))
            .subscribe({
                next: (res) => {
                    // Store the call_id so we can hang up through the backend later
                    this.activeCallId = res.call_id;

                    // Optimistically add outgoing call event
                    const event: TimelineEvent = {
                        id: res.call_id,
                        type: 'outgoing_call',
                        timestamp: new Date().toISOString(),
                        agent_name: this.representatives.find(r => r.is_me)?.name ?? null,
                        phone_number: res.to,
                        direction: 'outbound',
                        is_auto_dialer: false,
                    };
                    this.timelineEvents = [...this.timelineEvents, event];
                },
                error: (err) => {
                    // Free plan exhausted its 50-minute trial (feature 032):
                    // show the translated upgrade message and tear down the
                    // half-initialized Twilio device.
                    const detail = err?.error?.detail;
                    if (err?.status === 403 && detail?.code === 'FREE_PLAN_LIMIT_REACHED') {
                        this.toast.show('BILLING.FREE_LIMIT_REACHED_BODY');
                    }
                    this.twilioService.destroy();
                },
            });
    }

    // ── Hang out (agent disconnects from roll call without stopping the roll) ──

    onCallHungOut(callId: string | null): void {
        const effectiveCallId = callId ?? this.rollService.rollStats?.currentCallId ?? null;
        if (effectiveCallId) {
            this.beginAiProcessingFor(effectiveCallId);
        }
        this.rollService.beginOptimisticHangup(effectiveCallId);
    }

    // ── Call ended (hangup from agent) ────────────────────────────────────────

    onCallEnded(callId: string | null): void {
        const effectiveCallId = callId ?? (
            this.isRollActive ? (this.rollService.rollStats?.currentCallId ?? null) : null
        );
        if (effectiveCallId) {
            this.beginAiProcessingFor(effectiveCallId);
        }
        this.rollService.beginOptimisticHangup(effectiveCallId);
        this.activeCallId = null;
    }

    /**
     * Shared entry-point for both manual hangup and roll hang-out.
     * Sets the live phase to 'transcribing', records the call→lead mapping,
     * injects an optimistic ai_summary card into the timeline so the agent
     * sees loading immediately (before the recording webhook fires), and
     * starts the backstop poller.
     */
    private beginAiProcessingFor(callId: string): void {
        this.liveCallStatus = { ...this.liveCallStatus, [callId]: 'transcribing' };
        if (this.selectedLead) {
            this.callLeadMap = { ...this.callLeadMap, [callId]: this.selectedLead.lead_id };
        }
        const hasNonTerminal = this.timelineEvents.some(
            e => e.type === 'ai_summary'
                && (e.summary_status === 'queued' || e.summary_status === 'generating'),
        );
        if (!hasNonTerminal) {
            this.timelineEvents = [
                ...this.timelineEvents,
                {
                    id: `optimistic-ai-${callId}`,
                    type: 'ai_summary',
                    timestamp: new Date().toISOString(),
                    agent_name: null,
                    summary_status: 'queued',
                } as TimelineEvent,
            ];
        }
        this.startAiBackstop();
    }

    // ── Mobile ───────────────────────────────────────────────────────────────

    toggleMobileDrawer(): void {
        this.showMobileDrawer = !this.showMobileDrawer;
    }

    // ── AI-summary backstop ───────────────────────────────────────────────────

    /** Start a 30s × 4 poller that silently reloads the timeline when the
     *  AI processing pill is still showing — guards against a silent SSE failure. */
    private startAiBackstop(): void {
        this.stopAiBackstop();
        this.backstopCount = 0;

        this.visibilityHandler = () => {
            if (document.visibilityState === 'visible'
                && this.selectedLead
                && (this.liveProcessingPhase || this.hasNonTerminalAiEntry())) {
                this.loadTimeline(this.selectedLead.lead_id, { silent: true });
            }
        };
        document.addEventListener('visibilitychange', this.visibilityHandler);

        this.backstopSub = timer(this.BACKSTOP_INTERVAL_MS, this.BACKSTOP_INTERVAL_MS)
            .pipe(takeUntil(this.destroy$))
            .subscribe(() => {
                this.backstopCount++;
                if (this.backstopCount > this.BACKSTOP_MAX) {
                    this.stopAiBackstop();
                    return;
                }
                if (this.selectedLead && (this.liveProcessingPhase || this.hasNonTerminalAiEntry())) {
                    this.loadTimeline(this.selectedLead.lead_id, { silent: true });
                } else {
                    this.stopAiBackstop();
                }
            });
    }

    private stopAiBackstop(): void {
        this.backstopSub?.unsubscribe();
        this.backstopSub = undefined;
        if (this.visibilityHandler) {
            document.removeEventListener('visibilitychange', this.visibilityHandler);
            this.visibilityHandler = undefined;
        }
        this.backstopCount = 0;
    }

    private hasNonTerminalAiEntry(): boolean {
        return this.timelineEvents.some(
            ev => ev.type === 'ai_summary'
                && (ev.summary_status === 'queued' || ev.summary_status === 'generating'),
        );
    }

    // ── Private helpers ──────────────────────────────────────────────────────

    private filterLeadsByCampaign(): void {
        this.filteredLeads = this.allLeads.filter(l => l.campaign_id === this.selectedCampaignId);
    }

    // ── Selection persistence (refresh-survives via localStorage) ────────────
    // Mirrors the pattern used by leads.component.ts (LS_EXTRA_COLS_KEY).

    private persistSelectedCampaign(id: string): void {
        try { localStorage.setItem(LS_LAST_CAMPAIGN_KEY, id); } catch {}
    }
    private loadPersistedCampaign(): string {
        try { return localStorage.getItem(LS_LAST_CAMPAIGN_KEY) ?? ''; } catch { return ''; }
    }
    private persistSelectedLead(id: string): void {
        try { localStorage.setItem(LS_LAST_LEAD_KEY, id); } catch {}
    }
    private loadPersistedLead(): string {
        try { return localStorage.getItem(LS_LAST_LEAD_KEY) ?? ''; } catch { return ''; }
    }
    private clearPersistedLead(): void {
        try { localStorage.removeItem(LS_LAST_LEAD_KEY); } catch {}
    }
    private clearPersistedCampaign(): void {
        try { localStorage.removeItem(LS_LAST_CAMPAIGN_KEY); } catch {}
    }

    private mapLeadToItem(lead: import('../services/leads/lead.models').Lead, campaignId: string, campaignName: string): LeadManagementItem {
        return {
            lead_id:            lead.lead_id,
            campaign_id:        campaignId,
            campaign_name:      campaignName,
            phone_number:       lead.phone_number ?? '',
            name:               lead.name ?? '',
            email:              lead.email,
            status:             lead.status,
            follow_up_date:     lead.follow_up_date,
            meeting_at:            lead.meeting_at,
            meeting_end_at:        lead.meeting_end_at,
            meeting_location_type: lead.meeting_location_type,
            meeting_location_text: lead.meeting_location_text,
            creation_note:      null,   // populated from timeline full response
            tried_to_reach:     lead.tried_to_reach,
            sum_calls_performed: lead.sum_calls_performed,
            last_call_at:       lead.last_call_at,
            created_at:         lead.created_at,
            extra_data:         lead.extra_data,
        };
    }

    private mapUsersToRepresentatives(users: OrgUser[]): Representative[] {
        const myId = getStoredUserId();
        return users.map(u => ({
            user_id: u.user_id,
            name:    u.full_name,
            is_me:   u.user_id === myId,
        }));
    }
}
