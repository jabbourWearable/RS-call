import { Component, OnInit, DestroyRef, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Router, RouterLink } from '@angular/router';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule, TranslateService } from '@ngx-translate/core';

import { CampaignService } from '../services/campaigns/campaign.service';
import { DataCacheService } from '../services/data-cache/data-cache.service';
import {
    CampaignOverview,
    CampaignStatus,
    CallingAlgorithm,
    CreateCampaignRequest,
    UpdateCampaignRequest,
    UpdateCampaignSettingsRequest,
    PromptType,
    PromptTestRequest,
    PromptTestResponse,
} from '../services/campaigns/campaign.models';
import { OrgPhoneNumberService } from '../services/org-phone-numbers/org-phone-number.service';
import { OrgPhoneNumber } from '../services/org-phone-numbers/org-phone-number.models';
import { OrgSettingsService } from '../services/org-settings/org-settings.service';
import { AuthService } from '../services/auth/auth.service';
import { LeadStatusListComponent } from './lead-status-list/lead-status-list.component';
import { AiSection, AiSectionsComponent } from '../common/ai-sections/ai-sections.component';
import { environment } from '../../environments/environment';

// ─── Status badge colours ─────────────────────────────────────────────────────

export const CAMPAIGN_STATUS_BADGE: Record<CampaignStatus, string> = {
    draft:     'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300',
    active:    'bg-green-100 text-green-700 dark:bg-green-900/20 dark:text-green-400',
    paused:    'bg-amber-100 text-amber-700 dark:bg-amber-900/20 dark:text-amber-400',
    completed: 'bg-blue-100 text-blue-700 dark:bg-blue-900/20 dark:text-blue-400',
};

export const CAMPAIGN_STATUS_I18N: Record<CampaignStatus, string> = {
    draft:     'CAMPAIGNS.STATUS_DRAFT',
    active:    'CAMPAIGNS.STATUS_ACTIVE',
    paused:    'CAMPAIGNS.STATUS_PAUSED',
    completed: 'CAMPAIGNS.STATUS_COMPLETED',
};

// ─── Default Hebrew statuses ──────────────────────────────────────────────────

const DEFAULT_STATUSES = ['ממתין', 'ענה', 'לא רלוונטי', 'עסקה נסגרה', 'פולו אפ', 'פגישה', 'אל תתקשר'];

// ─── Form shape ───────────────────────────────────────────────────────────────

interface CampaignFormData {
    name: string;
    description: string;
    status: CampaignStatus;
    primary_phone_id: string;
    secondary_phone_id: string;
    change_number_after: string;
    max_calls_to_unanswered_lead: string;
    calling_algorithm: CallingAlgorithm;
    cooldown_minutes: string;
    ring_timeout_seconds: string;
    statusesArray: string[];
}

@Component({
    selector: 'app-campaigns',
    standalone: true,
    imports: [RouterLink, CommonModule, FormsModule, TranslateModule, LeadStatusListComponent, AiSectionsComponent],
    templateUrl: './campaigns.component.html',
    styleUrl: './campaigns.component.scss'
})
export class CampaignsComponent implements OnInit {

    private static readonly CAMPAIGNS_CACHE_KEY = 'campaigns:list';
    private static readonly CAMPAIGNS_CACHE_TTL_MS = 5 * 60 * 1000;

    // ─── Page state ──────────────────────────────────────────────────────────────

    campaigns: CampaignOverview[] = [];

    isLoading = false;
    successMessage = '';
    errorMessage = '';

    // ─── Feature flags ───────────────────────────────────────────────────────────

    readonly secondaryFieldsEnabled = environment.campaignSecondaryFieldsEnabled;

    // ─── Status helpers (exposed to template) ────────────────────────────────────

    readonly statusBadge = CAMPAIGN_STATUS_BADGE;
    readonly statusI18n  = CAMPAIGN_STATUS_I18N;
    readonly statusOptions: CampaignStatus[] = ['draft', 'active', 'paused', 'completed'];
    readonly algorithmOptions: CallingAlgorithm[] = ['priority', 'random', 'sequential'];

    // ─── Form dialog ─────────────────────────────────────────────────────────────

    showFormDialog  = false;
    isEditMode      = false;
    editingId: string | null = null;

    formData: CampaignFormData = this.blankForm();
    formErrors: { name?: string } = {};
    formSubmitting  = false;
    showSettings    = false;

    // ─── Summary prompt editing ────────────────────────────────────────────────────

    defaultSummaryPrompt  = '';
    promptLocked          = true;
    promptValue           = '';
    promptErrorKey        = '';
    promptSaving          = false;
    promptHasOverride     = false;

    // ─── Briefing prompt editing (parallel to summary prompt) ─────────────────

    defaultBriefingPrompt   = '';
    briefingPromptLocked    = true;
    briefingPromptValue     = '';
    briefingPromptErrorKey  = '';
    briefingPromptSaving    = false;
    briefingPromptHasOverride = false;

    // ─── Prompt test studio (owner only, feature 035 US3) ─────────────────────
    // Each panel runs the *sandbox* prompt (the live textarea value, including
    // unsaved edits) against a sample input via the stateless prompt-test
    // endpoint. `latest` holds the newest run; `previous` is kept visible for
    // before/after comparison while the owner iterates. Nothing here touches the
    // live campaign until the owner explicitly Saves via savePrompts().
    private readonly destroyRef = inject(DestroyRef);

    summaryTestOpen      = false;
    summaryTestSample    = '';
    summaryTestPending   = false;
    summaryTestErrorKey  = '';
    summaryTestLatest:   PromptTestResponse | null = null;
    summaryTestPrevious: PromptTestResponse | null = null;

    briefingTestOpen      = false;
    briefingTestSample    = '';
    briefingTestPending   = false;
    briefingTestErrorKey  = '';
    briefingTestLatest:   PromptTestResponse | null = null;
    briefingTestPrevious: PromptTestResponse | null = null;

    toggleSummaryTest(): void  { this.summaryTestOpen  = !this.summaryTestOpen; }
    toggleBriefingTest(): void { this.briefingTestOpen = !this.briefingTestOpen; }

    /** Generic sections envelope of a test result (new shape), or null. */
    testSections(res: PromptTestResponse | null): AiSection[] | null {
        return res?.sections ?? null;
    }

    /** Free-text / legacy-JSON fallback for a test result (when not the envelope). */
    formatTestOutput(res: PromptTestResponse | null): string {
        if (!res || res.status === 'error') { return ''; }
        if (res.sections && res.sections.length > 0) { return ''; }
        if (res.output_text) { return res.output_text; }
        if (res.summary_sections) { return JSON.stringify(res.summary_sections, null, 2); }
        return '';
    }

    runPromptTest(type: PromptType): void {
        const isSummary  = type === 'summary';
        const promptText = (isSummary ? this.promptValue : this.briefingPromptValue) ?? '';
        const sample     = (isSummary ? this.summaryTestSample : this.briefingTestSample) ?? '';
        if (!sample.trim()) { return; }

        if (isSummary) { this.summaryTestPending = true;  this.summaryTestErrorKey  = ''; }
        else           { this.briefingTestPending = true; this.briefingTestErrorKey = ''; }

        const body: PromptTestRequest = {
            prompt_type:  type,
            prompt_text:  promptText.trim(),
            sample_input: sample,
            campaign_id:  this.editingId ?? undefined,
        };

        this.campaignService.testPrompt(body)
            .pipe(takeUntilDestroyed(this.destroyRef))
            .subscribe({
                next: (res) => {
                    if (isSummary) {
                        this.summaryTestPrevious = this.summaryTestLatest;
                        this.summaryTestLatest   = res;
                        this.summaryTestPending  = false;
                        if (res.status === 'error') { this.summaryTestErrorKey = 'CAMPAIGN_SETTINGS.TEST_ERROR'; }
                    } else {
                        this.briefingTestPrevious = this.briefingTestLatest;
                        this.briefingTestLatest   = res;
                        this.briefingTestPending  = false;
                        if (res.status === 'error') { this.briefingTestErrorKey = 'CAMPAIGN_SETTINGS.TEST_ERROR'; }
                    }
                },
                error: () => {
                    if (isSummary) { this.summaryTestPending = false;  this.summaryTestErrorKey  = 'CAMPAIGN_SETTINGS.TEST_ERROR'; }
                    else           { this.briefingTestPending = false; this.briefingTestErrorKey = 'CAMPAIGN_SETTINGS.TEST_ERROR'; }
                },
            });
    }

    unlockPrompt(): void {
        if (!this.isEditMode) { return; }
        this.promptLocked   = false;
        this.promptErrorKey = '';
    }

    cancelPromptEdit(): void {
        const s = this.campaigns.find(c => c.campaign_id === this.editingId)?.settings;
        this.promptValue    = s?.summary_prompt_override ?? this.defaultSummaryPrompt;
        this.promptLocked   = true;
        this.promptErrorKey = '';
    }

    unlockBriefingPrompt(): void {
        if (!this.isEditMode) { return; }
        this.briefingPromptLocked   = false;
        this.briefingPromptErrorKey = '';
    }

    cancelBriefingPromptEdit(): void {
        const s = this.campaigns.find(c => c.campaign_id === this.editingId)?.settings;
        this.briefingPromptValue    = s?.briefing_prompt_override ?? this.defaultBriefingPrompt;
        this.briefingPromptLocked   = true;
        this.briefingPromptErrorKey = '';
    }

    saveBriefingPrompt(): void {
        if (!this.editingId) { return; }
        const trimmed = this.briefingPromptValue.trim();
        if (!trimmed) { this.briefingPromptErrorKey = 'CAMPAIGN_SETTINGS.ERROR_EMPTY'; return; }
        if (trimmed.length < 20) { this.briefingPromptErrorKey = 'CAMPAIGN_SETTINGS.ERROR_TOO_SHORT'; return; }
        if (trimmed.length > 4000) { this.briefingPromptErrorKey = 'CAMPAIGN_SETTINGS.ERROR_TOO_LONG'; return; }

        this.briefingPromptSaving   = true;
        this.briefingPromptErrorKey = '';
        this.campaignService.savePrompts(this.editingId, { briefing_prompt_override: trimmed }).subscribe({
            next: () => {
                this.briefingPromptHasOverride = true;
                this.briefingPromptValue       = trimmed;
                this.briefingPromptLocked      = true;
                this.briefingPromptSaving      = false;
                this.loadCampaigns(true);
            },
            error: (err) => {
                this.briefingPromptErrorKey = '';
                this.errorMessage           = this.extractError(err);
                this.briefingPromptSaving   = false;
            }
        });
    }

    revertBriefingPromptToDefault(): void {
        if (!this.editingId) { return; }
        if (!confirm(this.translate.instant('CAMPAIGN_SETTINGS.CONFIRM_REVERT'))) { return; }
        this.briefingPromptSaving = true;
        this.campaignService.savePrompts(this.editingId, { revert_briefing_prompt: true }).subscribe({
            next: () => {
                this.briefingPromptHasOverride = false;
                this.briefingPromptValue       = this.defaultBriefingPrompt;
                this.briefingPromptLocked      = true;
                this.briefingPromptSaving      = false;
                this.loadCampaigns(true);
            },
            error: (err) => {
                this.errorMessage         = this.extractError(err);
                this.briefingPromptSaving = false;
            }
        });
    }

    savePrompt(): void {
        if (!this.editingId) { return; }
        const trimmed = this.promptValue.trim();
        if (!trimmed) { this.promptErrorKey = 'CAMPAIGN_SETTINGS.ERROR_EMPTY'; return; }
        if (trimmed.length < 20) { this.promptErrorKey = 'CAMPAIGN_SETTINGS.ERROR_TOO_SHORT'; return; }
        if (trimmed.length > 4000) { this.promptErrorKey = 'CAMPAIGN_SETTINGS.ERROR_TOO_LONG'; return; }

        this.promptSaving   = true;
        this.promptErrorKey = '';
        this.campaignService.savePrompts(this.editingId, { summary_prompt_override: trimmed }).subscribe({
            next: () => {
                this.promptHasOverride = true;
                this.promptValue       = trimmed;
                this.promptLocked      = true;
                this.promptSaving      = false;
                this.loadCampaigns(true);
            },
            error: (err) => {
                this.promptErrorKey = '';
                this.errorMessage   = this.extractError(err);
                this.promptSaving   = false;
            }
        });
    }

    revertPromptToDefault(): void {
        if (!this.editingId) { return; }
        if (!confirm(this.translate.instant('CAMPAIGN_SETTINGS.CONFIRM_REVERT'))) { return; }
        this.promptSaving = true;
        this.campaignService.savePrompts(this.editingId, { revert_summary_prompt: true }).subscribe({
            next: () => {
                this.promptHasOverride = false;
                this.promptValue       = this.defaultSummaryPrompt;
                this.promptLocked      = true;
                this.promptSaving      = false;
                this.loadCampaigns(true);
            },
            error: (err) => {
                this.errorMessage = this.extractError(err);
                this.promptSaving = false;
            }
        });
    }

    // ─── Delete dialog ────────────────────────────────────────────────────────────

    showDeleteConfirm = false;
    deletingId: string | null = null;
    deletingName    = '';
    deleteSubmitting = false;

    // ─── Org phone numbers (for campaign settings dropdowns) ───────────────────

    orgPhoneNumbers: OrgPhoneNumber[] = [];

    // Whether the org has set a default prompt (feature 035) — drives the
    // "inheriting org default / system default" hint when a campaign has no override.
    orgHasSummaryDefault = false;
    orgHasBriefingDefault = false;

    constructor(
        private campaignService: CampaignService,
        private phoneNumberService: OrgPhoneNumberService,
        private translate: TranslateService,
        private router: Router,
        private dataCache: DataCacheService,
        public auth: AuthService,
        private orgSettingsService: OrgSettingsService,
    ) {}

    ngOnInit(): void {
        this.loadCampaigns();
        this.loadOrgPhoneNumbers();
        this.campaignService.getDefaultSummaryPrompt().subscribe({
            next: (res) => { this.defaultSummaryPrompt = res.default_prompt; },
        });
        this.campaignService.getDefaultBriefingPrompt().subscribe({
            next: (res) => { this.defaultBriefingPrompt = res.default_prompt; },
        });
        // Owner-only: know whether an org default exists so the campaign editor can
        // show what a non-overridden campaign inherits.
        if (this.auth.isOwner()) {
            this.orgSettingsService.getPrompts().subscribe({
                next: (p) => {
                    this.orgHasSummaryDefault = !!p.summary_prompt_default;
                    this.orgHasBriefingDefault = !!p.briefing_prompt_default;
                },
                error: () => { /* non-fatal */ },
            });
        }
    }

    // ─── Load ─────────────────────────────────────────────────────────────────────

    loadCampaigns(force = false): void {
        if (!force) {
            const cached = this.dataCache.peek<CampaignOverview[]>(
                CampaignsComponent.CAMPAIGNS_CACHE_KEY,
                CampaignsComponent.CAMPAIGNS_CACHE_TTL_MS,
            );
            if (cached) {
                this.campaigns = cached.value;
                this.errorMessage = '';
                if (!cached.fresh) { this.refreshCampaigns(); }
                return;
            }
        }

        this.isLoading = true;
        this.errorMessage = '';
        this.campaignService.allOverviews().subscribe({
            next: (campaigns) => {
                this.dataCache.set(
                    CampaignsComponent.CAMPAIGNS_CACHE_KEY,
                    campaigns,
                    CampaignsComponent.CAMPAIGNS_CACHE_TTL_MS,
                );
                this.campaigns = campaigns;
                this.isLoading = false;
            },
            error: (err) => {
                this.errorMessage = this.extractError(err);
                this.isLoading = false;
            }
        });
    }

    private refreshCampaigns(): void {
        this.campaignService.allOverviews().subscribe({
            next: (campaigns) => {
                this.dataCache.set(
                    CampaignsComponent.CAMPAIGNS_CACHE_KEY,
                    campaigns,
                    CampaignsComponent.CAMPAIGNS_CACHE_TTL_MS,
                );
                this.campaigns = campaigns;
            },
            error: () => { /* keep stale — silent */ },
        });
    }

    loadOrgPhoneNumbers(): void {
        this.phoneNumberService.list().subscribe({
            next: (numbers) => { this.orgPhoneNumbers = numbers; },
            error: () => { this.orgPhoneNumbers = []; }
        });
    }

    // ─── Navigation ──────────────────────────────────────────────────────────────

    viewLeads(campaignId: string): void {
        this.router.navigate(['/dashboard/leads'], { queryParams: { campaign: campaignId } });
    }

    importLeads(campaignId: string): void {
        this.router.navigate(['/dashboard/leads'], { queryParams: { campaign: campaignId, import: 'true' } });
    }

    // ─── Form dialog helpers ──────────────────────────────────────────────────────

    private blankForm(): CampaignFormData {
        return {
            name: '',
            description: '',
            status: 'draft',
            primary_phone_id: '',
            secondary_phone_id: '',
            change_number_after: '',
            max_calls_to_unanswered_lead: '3',
            calling_algorithm: 'priority',
            cooldown_minutes: '120',
            ring_timeout_seconds: '15',
            statusesArray: [...DEFAULT_STATUSES],
        };
    }

    openAddDialog(): void {
        this.isEditMode     = false;
        this.editingId      = null;
        this.formData       = this.blankForm();
        this.formErrors     = {};
        this.showSettings   = false;
        this.successMessage = '';
        this.showFormDialog = true;
    }

    openEditDialog(campaign: CampaignOverview): void {
        this.isEditMode   = true;
        this.editingId    = campaign.campaign_id;
        this.showSettings = false;
        this.formErrors   = {};
        this.successMessage = '';

        const s = campaign.settings;
        this.formData = {
            name:                         campaign.name,
            description:                  campaign.description ?? '',
            status:                       campaign.status,
            primary_phone_id:             s.primary_phone_id ?? '',
            secondary_phone_id:           s.secondary_phone_id ?? '',
            change_number_after:          s.change_number_after != null ? String(s.change_number_after) : '',
            max_calls_to_unanswered_lead: String(s.max_calls_to_unanswered_lead),
            calling_algorithm:            s.calling_algorithm,
            cooldown_minutes:             String(s.cooldown_minutes),
            ring_timeout_seconds:         String(s.ring_timeout_seconds ?? 15),
            statusesArray:                [...(s.campaign_status?.statuses ?? DEFAULT_STATUSES)],
        };

        this.promptHasOverride = !!s.summary_prompt_override;
        this.promptValue       = s.summary_prompt_override ?? this.defaultSummaryPrompt;
        this.promptLocked      = true;
        this.promptErrorKey    = '';

        this.briefingPromptHasOverride = !!s.briefing_prompt_override;
        this.briefingPromptValue       = s.briefing_prompt_override ?? this.defaultBriefingPrompt;
        this.briefingPromptLocked      = true;
        this.briefingPromptErrorKey    = '';

        this.showFormDialog = true;
    }

    closeFormDialog(): void {
        this.showFormDialog = false;
        this.formErrors     = {};
    }

    validateForm(): boolean {
        this.formErrors = {};
        if (!this.formData.name.trim()) {
            this.formErrors.name = this.translate.instant('CAMPAIGNS.ERROR_NAME_REQUIRED');
        }
        return Object.keys(this.formErrors).length === 0;
    }

    submitForm(): void {
        if (!this.validateForm()) { return; }
        this.formSubmitting = true;
        this.successMessage = '';
        this.errorMessage   = '';

        const settingsPayload: UpdateCampaignSettingsRequest = {
            primary_phone_id:             this.formData.primary_phone_id || null,
            max_calls_to_unanswered_lead: Number(this.formData.max_calls_to_unanswered_lead) || 3,
            calling_algorithm:            this.formData.calling_algorithm,
            cooldown_minutes:             this.formData.cooldown_minutes !== '' ? Number(this.formData.cooldown_minutes) : 120,
            ring_timeout_seconds:         this.formData.ring_timeout_seconds !== '' ? Math.max(5, Number(this.formData.ring_timeout_seconds)) : 15,
            campaign_status:              { statuses: this.formData.statusesArray.length > 0 ? this.formData.statusesArray : DEFAULT_STATUSES },
            ...(this.secondaryFieldsEnabled && {
                secondary_phone_id:  this.formData.secondary_phone_id || null,
                change_number_after: this.formData.change_number_after !== '' ? Number(this.formData.change_number_after) : null,
            }),
        };

        if (this.isEditMode && this.editingId) {
            const campaignPayload: UpdateCampaignRequest = {
                name:        this.formData.name.trim(),
                description: this.formData.description.trim() || undefined,
                status:      this.formData.status,
            };
            this.campaignService.update(this.editingId, campaignPayload).subscribe({
                next: (updated) => {
                    this.campaignService.updateSettings(this.editingId!, settingsPayload).subscribe({
                        next: () => {
                            this.dataCache.delete('dashboard:overview');
                            this.successMessage = this.translate.instant('CAMPAIGNS.SUCCESS_UPDATED');
                            this.formSubmitting  = false;
                            this.showFormDialog  = false;
                            this.loadCampaigns(true);
                        },
                        error: (err) => {
                            this.errorMessage   = this.extractError(err);
                            this.formSubmitting = false;
                        }
                    });
                },
                error: (err) => {
                    this.errorMessage   = this.extractError(err);
                    this.formSubmitting = false;
                }
            });
        } else {
            const createPayload: CreateCampaignRequest = {
                name:        this.formData.name.trim(),
                description: this.formData.description.trim() || undefined,
            };
            this.campaignService.create(createPayload).subscribe({
                next: (created) => {
                    this.campaignService.updateSettings(created.campaign_id, settingsPayload).subscribe({
                        next: () => {
                            this.dataCache.delete('dashboard:overview');
                            this.successMessage = this.translate.instant('CAMPAIGNS.SUCCESS_CREATED');
                            this.formSubmitting  = false;
                            this.showFormDialog  = false;
                            this.loadCampaigns(true);
                        },
                        error: (err) => {
                            // Campaign created but settings failed — still reload
                            this.dataCache.delete('dashboard:overview');
                            this.errorMessage   = this.extractError(err);
                            this.formSubmitting = false;
                            this.showFormDialog = false;
                            this.loadCampaigns(true);
                        }
                    });
                },
                error: (err) => {
                    this.errorMessage   = this.extractError(err);
                    this.formSubmitting = false;
                }
            });
        }
    }

    // ─── Delete dialog ────────────────────────────────────────────────────────────

    confirmDelete(campaign: CampaignOverview): void {
        this.deletingId   = campaign.campaign_id;
        this.deletingName = campaign.name;
        this.showDeleteConfirm = true;
    }

    cancelDelete(): void {
        this.showDeleteConfirm = false;
        this.deletingId   = null;
        this.deletingName = '';
    }

    executeDelete(): void {
        if (!this.deletingId) { return; }
        this.deleteSubmitting = true;
        this.campaignService.delete(this.deletingId).subscribe({
            next: () => {
                this.dataCache.delete('dashboard:overview');
                this.campaigns       = this.campaigns.filter(c => c.campaign_id !== this.deletingId);
                this.successMessage  = this.translate.instant('CAMPAIGNS.SUCCESS_DELETED');
                this.showDeleteConfirm = false;
                this.deletingId      = null;
                this.deletingName    = '';
                this.deleteSubmitting = false;
            },
            error: (err) => {
                this.errorMessage    = this.extractError(err);
                this.showDeleteConfirm = false;
                this.deleteSubmitting = false;
            }
        });
    }

    // ─── Helpers ─────────────────────────────────────────────────────────────────

    dismissMessages(): void { this.successMessage = ''; this.errorMessage = ''; }

    private extractError(err: any): string {
        if (err?.error?.detail) {
            if (Array.isArray(err.error.detail)) {
                return err.error.detail.map((e: any) => e.msg ?? JSON.stringify(e)).join(', ');
            }
            return err.error.detail;
        }
        return err?.message ?? 'An unexpected error occurred.';
    }

    trackById(_: number, item: CampaignOverview): string { return item.campaign_id; }
}
