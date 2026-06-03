import {
    Component, Input, Output, EventEmitter,
    OnInit, OnDestroy, inject, signal, computed,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { TranslateModule } from '@ngx-translate/core';
import { Subject, debounceTime, distinctUntilChanged, takeUntil } from 'rxjs';

import { ScheduledMeetingsService } from '../services/scheduled-meetings/scheduled-meetings.service';
import {
    MeetingEvent,
    MeetingLocationType,
    REPLACEMENT_STATUSES,
} from '../services/scheduled-meetings/scheduled-meetings.models';
import { LeadService } from '../services/leads/lead.service';
import { Lead, LeadBriefing, LeadStatusValue } from '../services/leads/lead.models';
import { CampaignService } from '../services/campaigns/campaign.service';
import { Campaign } from '../services/campaigns/campaign.models';
import { AuthService } from '../services/auth/auth.service';
import { CurrentUser } from '../services/auth/auth.models';

@Component({
    selector: 'app-meeting-form',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslateModule],
    templateUrl: './meeting-form.component.html',
})
export class MeetingFormComponent implements OnInit, OnDestroy {
    @Input({ required: true }) mode!: 'add' | 'edit';
    @Input() meeting: MeetingEvent | null = null;
    @Input() prefillDate: string | null = null;
    @Input() prefillTime: string | null = null;

    @Output() saved    = new EventEmitter<void>();
    @Output() deleted  = new EventEmitter<void>();
    @Output() cancelled = new EventEmitter<void>();

    private readonly meetingsSvc   = inject(ScheduledMeetingsService);
    private readonly leadService   = inject(LeadService);
    private readonly campaignSvc   = inject(CampaignService);
    private readonly authService   = inject(AuthService);
    private readonly router        = inject(Router);
    private readonly destroy$      = new Subject<void>();
    private readonly search$       = new Subject<string>();

    readonly replacementStatuses: LeadStatusValue[] = REPLACEMENT_STATUSES;

    // ─── Form state ──────────────────────────────────────────────────────────────

    date          = signal('');
    startTime     = signal('');
    endTime       = signal('');
    locationType  = signal<MeetingLocationType>('none');
    locationText  = signal('');

    // Add mode: campaign picker (local-filtered, searchable)
    campaigns         = signal<Campaign[]>([]);
    campaignSearch    = signal('');
    selectedCampaign  = signal<Campaign | null>(null);
    showCampaignDropdown = signal(false);
    filteredCampaigns = computed(() => {
        const q = this.campaignSearch().trim().toLowerCase();
        const all = this.campaigns();
        if (!q) return all;
        return all.filter(c => (c.name || '').toLowerCase().includes(q));
    });

    // Add mode: lead picker (scoped to selected campaign, server q search)
    leadSearch    = signal('');
    leadResults   = signal<Lead[]>([]);
    selectedLead  = signal<Lead | null>(null);
    searchLoading = signal(false);
    showDropdown  = signal(false);

    // Add mode: external toggle + fields
    isExternal     = signal(false);
    externalName   = signal('');
    externalPhone  = signal('');

    // Responsible agent
    agents          = signal<CurrentUser[]>([]);
    selectedAgentId = signal<string | null>(null);
    canAssign       = signal(false);

    // UI state
    saving             = signal(false);
    error              = signal<string | null>(null);
    showDeleteConfirm  = signal(false);
    replacementStatus  = signal<LeadStatusValue | null>(null);
    deleting           = signal(false);

    // US4: AI briefing
    briefing        = signal<LeadBriefing | null>(null);
    briefingLoading = signal(false);

    ngOnInit(): void {
        // ── Permission lock (D3): members may only assign meetings to themselves.
        const me = this.authService.currentUser();
        const canAssign = !!me && (me.role === 'admin' || me.role === 'owner');
        this.canAssign.set(canAssign);

        if (this.mode === 'edit' && this.meeting) {
            this._prefillFromMeeting(this.meeting);
            this._loadBriefing(this.meeting.lead_id);
            this.selectedAgentId.set(this.meeting.scheduled_by ?? (me ? me.user_id : null));
        } else {
            if (this.prefillDate) this.date.set(this.prefillDate);
            if (this.prefillTime) this.startTime.set(this.prefillTime);
            // Add mode defaults to the current user as responsible agent.
            this.selectedAgentId.set(me ? me.user_id : null);
            this._loadCampaigns();
        }

        // Load the org's active users for the responsible-agent <select>.
        this._loadAgents();

        // Debounced lead search (add mode), scoped to the chosen campaign.
        this.search$.pipe(
            debounceTime(300),
            distinctUntilChanged(),
            takeUntil(this.destroy$),
        ).subscribe(q => this._fetchLeads(q));
    }

    /** Load the selected campaign's leads (optionally filtered by `q`) into the dropdown. */
    private _fetchLeads(q: string): void {
        const campaign = this.selectedCampaign();
        if (!campaign) { this.leadResults.set([]); this.searchLoading.set(false); return; }
        this.searchLoading.set(true);
        this.leadService.listLeads(campaign.campaign_id, { all: true, q }).pipe(takeUntil(this.destroy$)).subscribe({
            // Cap the list so a large campaign stays snappy — typing narrows it further.
            next: (res) => { this.leadResults.set(res.items.slice(0, 50)); this.searchLoading.set(false); },
            error: ()  => this.searchLoading.set(false),
        });
    }

    ngOnDestroy(): void {
        this.destroy$.next();
        this.destroy$.complete();
    }

    // ─── Loaders ──────────────────────────────────────────────────────────────────

    private _loadCampaigns(): void {
        this.campaignSvc.list().pipe(takeUntil(this.destroy$)).subscribe({
            next: (list) => this.campaigns.set(list),
            error: ()  => this.campaigns.set([]),
        });
    }

    private _loadAgents(): void {
        this.authService.getOrgUsers().pipe(takeUntil(this.destroy$)).subscribe({
            next: (users) => this.agents.set(users.filter(u => u.is_active)),
            error: ()  => this.agents.set([]),
        });
    }

    // ─── Campaign search (add mode) ─────────────────────────────────────────────────

    onCampaignSearchInput(value: string): void {
        this.campaignSearch.set(value);
        this.selectedCampaign.set(null);
        // Reset the dependent lead picker whenever the campaign changes.
        this.selectedLead.set(null);
        this.leadSearch.set('');
        this.leadResults.set([]);
        this.showCampaignDropdown.set(true);
    }

    selectCampaign(campaign: Campaign): void {
        this.selectedCampaign.set(campaign);
        this.campaignSearch.set(campaign.name);
        this.showCampaignDropdown.set(false);
        // Reset the dependent lead picker and preload this campaign's leads so the
        // dropdown is populated as soon as the user focuses it (no typing required).
        this.selectedLead.set(null);
        this.leadSearch.set('');
        this._fetchLeads('');
    }

    toggleExternal(): void {
        const next = !this.isExternal();
        this.isExternal.set(next);
        this.error.set(null);
        if (next) {
            // Switching to external: clear campaign/lead selection.
            this.selectedCampaign.set(null);
            this.campaignSearch.set('');
            this.showCampaignDropdown.set(false);
            this.selectedLead.set(null);
            this.leadSearch.set('');
            this.leadResults.set([]);
        } else {
            // Switching back to campaign mode: clear external fields.
            this.externalName.set('');
            this.externalPhone.set('');
        }
    }

    // ─── Lead search (add mode) ───────────────────────────────────────────────────

    onLeadSearchInput(value: string): void {
        this.leadSearch.set(value);
        this.selectedLead.set(null);
        this.showDropdown.set(true);
        this.search$.next(value);
    }

    selectLead(lead: Lead): void {
        this.selectedLead.set(lead);
        this.leadSearch.set(lead.name || lead.phone_number || lead.lead_id);
        this.showDropdown.set(false);
    }

    // ─── Save ────────────────────────────────────────────────────────────────────

    save(): void {
        this.error.set(null);

        const dateStr = this.date();
        const timeStr = this.startTime();

        if (this.mode === 'add' && this.isExternal()) {
            // ── External meeting (name + phone, no campaign) ─────────────────────
            const name  = this.externalName().trim();
            const phone = this.externalPhone().trim();
            if (!name || !phone) { this.error.set('SCHEDULED_MEETINGS.NAME_PHONE_REQUIRED'); return; }

            const times = this._buildMeetingTimes(dateStr, timeStr);
            if (!times) return;

            this.saving.set(true);
            this.meetingsSvc.createExternalMeeting({
                name,
                phone_number:          phone,
                meeting_at:            times.meetingAt,
                meeting_end_at:        times.meetingEndAt,
                meeting_location_type: this.locationType(),
                meeting_location_text: this.locationType() === 'location' ? this.locationText() : null,
                meeting_agent_id:      this.selectedAgentId(),
            }).subscribe({
                next: () => { this.saving.set(false); this.saved.emit(); },
                error: () => { this.saving.set(false); this.error.set('SCHEDULED_MEETINGS.SAVE_ERROR'); },
            });
            return;
        }

        // ── Campaign-backed meeting (add: pick campaign + lead; edit: fixed lead) ──
        let leadId: string;
        let campaignId: string;
        if (this.mode === 'edit') {
            if (!this.meeting) { this.error.set('SCHEDULED_MEETINGS.LEAD_LABEL'); return; }
            leadId     = this.meeting.lead_id;
            campaignId = this.meeting.campaign_id;
        } else {
            const campaign = this.selectedCampaign();
            if (!campaign) { this.error.set('SCHEDULED_MEETINGS.CAMPAIGN_REQUIRED'); return; }
            const lead = this.selectedLead();
            if (!lead) { this.error.set('SCHEDULED_MEETINGS.LEAD_LABEL'); return; }
            leadId     = lead.lead_id;
            campaignId = campaign.campaign_id;
        }

        const times = this._buildMeetingTimes(dateStr, timeStr);
        if (!times) return;

        this.saving.set(true);
        this.meetingsSvc.saveMeeting({
            lead_id:               leadId,
            campaign_id:           campaignId,
            meeting_at:            times.meetingAt,
            meeting_end_at:        times.meetingEndAt,
            meeting_location_type: this.locationType(),
            meeting_location_text: this.locationType() === 'location' ? this.locationText() : null,
            meeting_agent_id:      this.selectedAgentId(),
        }).subscribe({
            next: () => { this.saving.set(false); this.saved.emit(); },
            error: () => { this.saving.set(false); this.error.set('SCHEDULED_MEETINGS.SAVE_ERROR'); },
        });
    }

    /** Validate date/start/end and return ISO strings, or null after setting an error. */
    private _buildMeetingTimes(dateStr: string, timeStr: string): { meetingAt: string; meetingEndAt: string | null } | null {
        if (!dateStr || !timeStr) { this.error.set('SCHEDULED_MEETINGS.DATE_LABEL'); return null; }

        const meetingAt = `${dateStr}T${timeStr}:00`;
        if (!this._isFuture(meetingAt)) {
            this.error.set('SCHEDULED_MEETINGS.PAST_DATE_ERROR');
            return null;
        }

        // Optional end time — must be after the start time (same calendar day).
        const endStr = this.endTime();
        let meetingEndAt: string | null = null;
        if (endStr) {
            meetingEndAt = `${dateStr}T${endStr}:00`;
            if (meetingEndAt <= meetingAt) {
                this.error.set('SCHEDULED_MEETINGS.END_BEFORE_START_ERROR');
                return null;
            }
        }
        return { meetingAt, meetingEndAt };
    }

    // ─── Delete ──────────────────────────────────────────────────────────────────

    showDelete(): void {
        this.showDeleteConfirm.set(true);
    }

    confirmDelete(): void {
        const status = this.replacementStatus();
        if (!status) { this.error.set('SCHEDULED_MEETINGS.REPLACEMENT_STATUS'); return; }
        if (!this.meeting) return;

        this.deleting.set(true);
        this.meetingsSvc.deleteMeeting({
            lead_id:            this.meeting.lead_id,
            campaign_id:        this.meeting.campaign_id,
            replacement_status: status,
        }).subscribe({
            next: () => { this.deleting.set(false); this.deleted.emit(); },
            error: () => { this.deleting.set(false); this.error.set('SCHEDULED_MEETINGS.DELETE_ERROR'); },
        });
    }

    // ─── View Lead ───────────────────────────────────────────────────────────────

    viewFullLead(): void {
        if (!this.meeting) return;
        this.router.navigate(['/dashboard/lead-management'], {
            queryParams: { leadId: this.meeting.lead_id, campaignId: this.meeting.campaign_id },
        });
        this.cancelled.emit();
    }

    // ─── AI briefing excerpt ─────────────────────────────────────────────────────

    get briefingExcerpt(): string {
        const text = this.briefing()?.briefing_text;
        if (!text) return '';
        return text.length > 200 ? text.slice(0, 197) + '…' : text;
    }

    // ─── Helpers ─────────────────────────────────────────────────────────────────

    private _prefillFromMeeting(m: MeetingEvent): void {
        const dt = new Date(m.meeting_at);
        const pad = (n: number) => String(n).padStart(2, '0');
        this.date.set(`${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`);
        this.startTime.set(`${pad(dt.getHours())}:${pad(dt.getMinutes())}`);
        if (m.meeting_end_at) {
            const end = new Date(m.meeting_end_at);
            this.endTime.set(`${pad(end.getHours())}:${pad(end.getMinutes())}`);
        }
        this.locationType.set(m.meeting_location_type);
        this.locationText.set(m.meeting_location_text ?? '');
    }

    private _loadBriefing(leadId: string): void {
        this.briefingLoading.set(true);
        this.leadService.getLeadBriefing(leadId).pipe(takeUntil(this.destroy$)).subscribe({
            next: (b) => { this.briefing.set(b); this.briefingLoading.set(false); },
            error: ()  => this.briefingLoading.set(false),
        });
    }

    private _isFuture(isoString: string): boolean {
        return new Date(isoString) > new Date();
    }

    /** Whether a user_id is present in the active-agents dropdown list. */
    agentInList(userId: string | null): boolean {
        if (!userId) return false;
        return this.agents().some(a => a.user_id === userId);
    }
}
