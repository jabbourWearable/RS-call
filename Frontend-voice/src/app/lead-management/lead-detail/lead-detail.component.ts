import { Component, EventEmitter, Input, Output, OnChanges, OnInit, OnDestroy, SimpleChanges, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule } from '@ngx-translate/core';
import { Subscription } from 'rxjs';
import { LeadManagementItem, PerformanceStats, Representative } from '../lead-management.models';
import { TwilioVoiceService } from '../twilio-voice.service';
import { RollService } from '../roll.service';
import { WhatsappLinkService } from '../../services/whatsapp/whatsapp-link.service';
import { DateInputLangDirective } from '../../common/date-input-lang.directive';
import { FlatpickrDateDirective } from '../../common/flatpickr-date.directive';

const STATUS_I18N: Record<string, string> = {
    'ממתין':        'LEAD_MANAGEMENT.STATUS_PENDING',
    'ענה':          'LEAD_MANAGEMENT.STATUS_ANSWERED',
    'לא ענה':       'LEAD_MANAGEMENT.STATUS_NO_ANSWER',
    'לא רלוונטי':   'LEAD_MANAGEMENT.STATUS_NOT_RELEVANT',
    'עסקה נסגרה':   'LEAD_MANAGEMENT.STATUS_CLOSED_DEAL',
    'פולו אפ':      'LEAD_MANAGEMENT.STATUS_FOLLOW_UP',
    'אל תתקשר':     'LEAD_MANAGEMENT.STATUS_DO_NOT_CALL',
};

@Component({
    selector: 'app-lead-detail',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslateModule, DateInputLangDirective, FlatpickrDateDirective],
    templateUrl: './lead-detail.component.html',
    styleUrls: ['./lead-detail.component.scss'],
})
export class LeadDetailComponent implements OnChanges, OnInit, OnDestroy {
    @Input() lead: LeadManagementItem | null = null;
    @Input() representatives: Representative[] = [];
    @Input() performance: PerformanceStats | null = null;
    @Input() isRollActive = false;
    @Input() rollCallActive = false;
    @Input() activeCallId: string | null = null;
    @Input() statusGateActive = false;

    @Output() statusChanged = new EventEmitter<{ leadId: string; status: string; followUpDate?: string; representativeId?: string; comment?: string }>();
    @Output() statusPreview = new EventEmitter<string>();
    @Output() callInitiated = new EventEmitter<string>(); // lead_id
    @Output() callEnded = new EventEmitter<string | null>(); // call_id
    @Output() callHungOut = new EventEmitter<string | null>(); // call_id — hang out during roll

    private twilioService = inject(TwilioVoiceService);
    private rollService = inject(RollService);
    private waLink = inject(WhatsappLinkService);

    currentTab: 'actions' | 'performance' = 'actions';

    // Call controls state
    isCallActive = false;
    isMuted = false;
    isHangingOut = false;

    // Form state
    selectedStatus = '';
    followUpDate = '';
    followUpTime = '';
    selectedRepresentativeId = '';
    commentText = '';

    // Save state
    isSaving = false;
    hasUnsavedChanges = false;

    // Snapshot of initial values for dirty tracking
    private _initialStatus = '';
    private _initialFollowUpDate = '';
    private _initialFollowUpTime = '';
    private _initialRepresentativeId = '';

    // Twilio subscription
    private incomingSub: Subscription | null = null;
    private rollbackSub: Subscription | null = null;

    ngOnInit(): void {
        // Subscribe to Twilio incoming call state.
        // When the call disconnects (incoming$ emits null), auto-reset call UI.
        this.incomingSub = this.twilioService.incoming$.subscribe(call => {
            if (!call && this.isCallActive) {
                // The call was disconnected (either by remote party or backend)
                this.isCallActive = false;
                this.isMuted = false;
            }
        });

        // Restore call controls if the optimistic hangup fails or times out (T017).
        this.rollbackSub = this.rollService.optimisticRollback$.subscribe(() => {
            this.isCallActive = true;
            this.isMuted = false;
            this.isHangingOut = false;
        });
    }

    ngOnDestroy(): void {
        this.incomingSub?.unsubscribe();
        this.rollbackSub?.unsubscribe();
    }

    ngOnChanges(changes: SimpleChanges): void {
        if (changes['lead'] && this.lead) {
            this.selectedStatus = this.lead.status.current;
            this.followUpDate = this.lead.follow_up_date
                ? new Date(this.lead.follow_up_date).toISOString().slice(0, 10)
                : '';
            this.followUpTime = this.lead.follow_up_date
                ? new Date(this.lead.follow_up_date).toTimeString().slice(0, 5)
                : '';
            // Default to "me"
            const me = this.representatives.find(r => r.is_me);
            this.selectedRepresentativeId = me ? me.user_id : '';
            this.commentText = '';
            this.isCallActive = false;
            this.isMuted = false;
            this.isHangingOut = false;
            this.hasUnsavedChanges = false;
            this.isSaving = false;

            // Store initial snapshot for dirty tracking
            this._initialStatus = this.selectedStatus;
            this._initialFollowUpDate = this.followUpDate;
            this._initialFollowUpTime = this.followUpTime;
            this._initialRepresentativeId = this.selectedRepresentativeId;
        }
    }

    switchTab(tab: 'actions' | 'performance'): void {
        this.currentTab = tab;
    }

    // ── Call controls ────────────────────────────────────────────────────────

    startCall(): void {
        if (this.lead) {
            this.isCallActive = true;
            this.callInitiated.emit(this.lead.lead_id);
        }
    }

    hangUp(): void {
        this.twilioService.hangup();
        this.callEnded.emit(this.activeCallId);
        this.isCallActive = false;
        this.isHangingOut = true; // prevent re-click while backend request is in-flight (T021)
        this.isMuted = false;
    }

    hangOut(): void {
        // Disconnect the agent's WebRTC leg without stopping the roll.
        // The backend terminates the conference → Twilio fires the recording
        // webhook → transcript + AI run automatically, same as a normal hang-up.
        this.twilioService.hangup();
        this.isHangingOut = true;
        this.callHungOut.emit(this.activeCallId);
    }

    toggleMute(): void {
        this.isMuted = !this.isMuted;
        this.twilioService.setMute(this.isMuted);
    }

    // ── Status ───────────────────────────────────────────────────────────────

    markDirty(): void {
        this.hasUnsavedChanges =
            this.selectedStatus !== this._initialStatus ||
            this.followUpDate !== this._initialFollowUpDate ||
            this.followUpTime !== this._initialFollowUpTime ||
            this.selectedRepresentativeId !== this._initialRepresentativeId ||
            this.commentText.trim().length > 0;
    }

    onStatusSelectChange(): void {
        this.markDirty();
        this.statusPreview.emit(this.selectedStatus);
    }

    saveSettings(): void {
        if (!this.lead || this.isSaving) return;
        this.isSaving = true;

        const payload: { leadId: string; status: string; followUpDate?: string; representativeId?: string; comment?: string } = {
            leadId: this.lead.lead_id,
            status: this.selectedStatus,
        };
        if (this.selectedStatus === 'פולו אפ' && this.followUpDate) {
            payload.followUpDate = `${this.followUpDate}T${this.followUpTime || '00:00'}:00`;
        }
        if (this.selectedRepresentativeId) {
            payload.representativeId = this.selectedRepresentativeId;
        }
        if (this.commentText.trim()) {
            payload.comment = this.commentText.trim();
        }
        this.statusChanged.emit(payload);

        // Update snapshot after save
        this._initialStatus = this.selectedStatus;
        this._initialFollowUpDate = this.followUpDate;
        this._initialFollowUpTime = this.followUpTime;
        this._initialRepresentativeId = this.selectedRepresentativeId;
        this.commentText = '';
        this.hasUnsavedChanges = false;
        this.isSaving = false;
    }

    openLeadWhatsApp(): void {
        let phone = this.lead?.phone_number ?? '';
        if (phone.startsWith('0')) {
            phone = '+972' + phone.slice(1);
        }
        const url = this.waLink.buildChatUrl(phone, '');
        if (url) window.open(url, '_blank');
    }

    getStatusI18n(status: string): string {
        return STATUS_I18N[status] ?? status;
    }

    get isFollowUp(): boolean {
        return this.selectedStatus === 'פולו אפ';
    }

    // ── Performance helpers ──────────────────────────────────────────────────

    formatMinutes(seconds: number): string {
        const h = Math.floor(seconds / 3600);
        const m = Math.floor((seconds % 3600) / 60);
        if (h > 0) return `${h}h ${m}m`;
        return `${m}m`;
    }
}
