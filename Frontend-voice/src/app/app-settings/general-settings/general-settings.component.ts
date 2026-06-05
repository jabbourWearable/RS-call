import { Component, OnInit, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule, TranslateService } from '@ngx-translate/core';

import { environment } from '../../../environments/environment';
import { AuthService } from '../../services/auth/auth.service';
import { OrgSettingsService } from '../../services/org-settings/org-settings.service';
import { OrgSettings } from '../../services/org-settings/org-settings.models';
import { TimezoneService } from '../../services/timezone/timezone.service';
import { WhatsappLinkService } from '../../services/whatsapp/whatsapp-link.service';
import { CampaignService } from '../../services/campaigns/campaign.service';
import { PromptEditorComponent } from '../../common/prompt-editor/prompt-editor.component';

@Component({
    selector: 'app-general-settings',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslateModule, PromptEditorComponent],
    templateUrl: './general-settings.component.html',
    styleUrl: './general-settings.component.scss',
})
export class GeneralSettingsComponent implements OnInit {
    private readonly orgSettingsService = inject(OrgSettingsService);
    private readonly authService = inject(AuthService);
    private readonly whatsapp = inject(WhatsappLinkService);
    private readonly translate = inject(TranslateService);
    private readonly timezoneService = inject(TimezoneService);
    private readonly campaignService = inject(CampaignService);

    settings: OrgSettings | null = null;
    isLoading = false;
    errorMessage = '';
    successMessage = '';

    isEditing = false;
    editOrgName = '';
    editBusType = '';
    editTimezone = '';
    validationError = '';
    isSaving = false;

    /** Curated zones surfaced as the primary picker (FR-001a). */
    readonly curatedZones = this.timezoneService.curatedZones;

    /** Search-all-IANA-zones fallback state. */
    showAllZones = false;
    timezoneSearch = '';
    searchResults: string[] = [];

    readonly isAdmin = computed(() => {
        const role = this.authService.currentUser()?.role;
        return role === 'owner' || role === 'admin';
    });

    /** Org-level default AI prompts are owner-only (feature 035), even though the
     *  rest of this page is admin-accessible. */
    readonly isOwner = computed(() => this.authService.currentUser()?.role === 'owner');

    // ─── Org-level default AI prompts (owner-only, feature 035) ──────────────
    private defaultSummaryPrompt = '';
    private defaultBriefingPrompt = '';
    orgSummaryValue = '';
    orgSummaryHasOverride = false;
    orgSummarySaving = false;
    orgBriefingValue = '';
    orgBriefingHasOverride = false;
    orgBriefingSaving = false;
    promptsError = '';

    ngOnInit(): void {
        this.loadSettings();
        this.loadOrgPrompts();
    }

    private loadOrgPrompts(): void {
        if (!this.isOwner()) return;

        this.campaignService.getDefaultSummaryPrompt().subscribe((v) => {
            this.defaultSummaryPrompt = v.default_prompt;
            if (!this.orgSummaryHasOverride) this.orgSummaryValue = this.defaultSummaryPrompt;
        });
        this.campaignService.getDefaultBriefingPrompt().subscribe((v) => {
            this.defaultBriefingPrompt = v.default_prompt;
            if (!this.orgBriefingHasOverride) this.orgBriefingValue = this.defaultBriefingPrompt;
        });
        this.orgSettingsService.getPrompts().subscribe({
            next: (p) => {
                this.orgSummaryHasOverride = !!p.summary_prompt_default;
                this.orgSummaryValue = p.summary_prompt_default ?? this.defaultSummaryPrompt;
                this.orgBriefingHasOverride = !!p.briefing_prompt_default;
                this.orgBriefingValue = p.briefing_prompt_default ?? this.defaultBriefingPrompt;
            },
            error: () => { /* non-fatal — editors fall back to system defaults */ },
        });
    }

    onSaveOrgSummary(text: string): void {
        this.orgSummarySaving = true;
        this.promptsError = '';
        this.orgSettingsService.savePrompts({ summary_prompt_default: text }).subscribe({
            next: (p) => {
                this.orgSummaryHasOverride = !!p.summary_prompt_default;
                this.orgSummaryValue = p.summary_prompt_default ?? this.defaultSummaryPrompt;
                this.orgSummarySaving = false;
            },
            error: (err) => { this.promptsError = this.extractError(err); this.orgSummarySaving = false; },
        });
    }

    onRevertOrgSummary(): void {
        this.orgSummarySaving = true;
        this.promptsError = '';
        this.orgSettingsService.savePrompts({ revert_summary_prompt: true }).subscribe({
            next: (p) => {
                this.orgSummaryHasOverride = !!p.summary_prompt_default;
                this.orgSummaryValue = p.summary_prompt_default ?? this.defaultSummaryPrompt;
                this.orgSummarySaving = false;
            },
            error: (err) => { this.promptsError = this.extractError(err); this.orgSummarySaving = false; },
        });
    }

    onSaveOrgBriefing(text: string): void {
        this.orgBriefingSaving = true;
        this.promptsError = '';
        this.orgSettingsService.savePrompts({ briefing_prompt_default: text }).subscribe({
            next: (p) => {
                this.orgBriefingHasOverride = !!p.briefing_prompt_default;
                this.orgBriefingValue = p.briefing_prompt_default ?? this.defaultBriefingPrompt;
                this.orgBriefingSaving = false;
            },
            error: (err) => { this.promptsError = this.extractError(err); this.orgBriefingSaving = false; },
        });
    }

    onRevertOrgBriefing(): void {
        this.orgBriefingSaving = true;
        this.promptsError = '';
        this.orgSettingsService.savePrompts({ revert_briefing_prompt: true }).subscribe({
            next: (p) => {
                this.orgBriefingHasOverride = !!p.briefing_prompt_default;
                this.orgBriefingValue = p.briefing_prompt_default ?? this.defaultBriefingPrompt;
                this.orgBriefingSaving = false;
            },
            error: (err) => { this.promptsError = this.extractError(err); this.orgBriefingSaving = false; },
        });
    }

    loadSettings(): void {
        this.isLoading = true;
        this.errorMessage = '';
        this.orgSettingsService.get().subscribe({
            next: (settings) => {
                this.settings = settings;
                this.isLoading = false;
            },
            error: (err) => {
                this.errorMessage = this.extractError(err);
                this.isLoading = false;
            },
        });
    }

    enterEdit(): void {
        if (!this.settings || !this.isAdmin()) return;
        this.editOrgName = this.settings.org_name;
        this.editBusType = this.settings.bus_type ?? '';
        this.editTimezone = this.settings.timezone;
        this.validationError = '';
        this.isEditing = true;
        this.showAllZones = false;
        this.timezoneSearch = '';
        this.searchResults = [];
    }

    cancelEdit(): void {
        this.isEditing = false;
        this.validationError = '';
        this.showAllZones = false;
    }

    save(): void {
        if (!this.settings) return;
        const orgName = this.editOrgName.trim();
        if (orgName.length < 2) {
            this.validationError = this.translate.instant(
                'APP_SETTINGS.FIELD_ORG_NAME_MIN_LENGTH'
            );
            return;
        }
        if (!this.timezoneService.isValidZone(this.editTimezone)) {
            this.validationError = this.translate.instant(
                'APP_SETTINGS.TIMEZONE_INVALID'
            );
            return;
        }
        this.validationError = '';
        this.isSaving = true;
        const timezoneChanged = this.editTimezone !== this.settings.timezone
            || this.settings.timezone_is_default;
        this.orgSettingsService
            .update({
                org_name: orgName,
                bus_type: this.editBusType.trim() || null,
                // Always send the timezone field so the backend flips
                // `timezone_is_default` off (US3-AC2) — even when the value
                // equals the current default.
                timezone: this.editTimezone,
            })
            .subscribe({
                next: (updated) => {
                    this.settings = updated;
                    this.isEditing = false;
                    this.isSaving = false;
                    this.successMessage = this.translate.instant(
                        'APP_SETTINGS.SAVE_SUCCESS'
                    );
                    if (timezoneChanged) {
                        // Refresh the user-context payload so every app
                        // surface picks up the new org timezone immediately.
                        this.authService.fetchCurrentUser().subscribe({
                            error: () => {
                                // Non-fatal — user can reload manually.
                            },
                        });
                    }
                },
                error: (err) => {
                    this.errorMessage = this.extractError(err);
                    this.isSaving = false;
                },
            });
    }

    /** Format a zone for the dropdown — "Asia/Jerusalem (UTC+3)". */
    formatZoneOption(zone: string): string {
        return `${zone} (${this.timezoneService.offsetLabel(zone)})`;
    }

    toggleAllZones(): void {
        this.showAllZones = !this.showAllZones;
        if (this.showAllZones) {
            this.searchResults = this.timezoneService.searchZones('');
        }
    }

    onTimezoneSearch(): void {
        this.searchResults = this.timezoneService
            .searchZones(this.timezoneSearch)
            .slice(0, 50);
    }

    pickFromSearch(zone: string): void {
        this.editTimezone = zone;
        this.showAllZones = false;
        this.timezoneSearch = '';
    }

    requestUpgrade(): void {
        if (!this.settings) return;
        const message = this.translate.instant('APP_SETTINGS.UPGRADE_WA_MESSAGE', {
            org_name: this.settings.org_name,
            plan: this.settings.plan,
        });
        const url = this.whatsapp.buildChatUrl(
            environment.adminWhatsAppNumber,
            message
        );
        if (url) {
            window.open(url, '_blank', 'noopener');
        }
    }

    dismissMessages(): void {
        this.successMessage = '';
        this.errorMessage = '';
    }

    private extractError(err: any): string {
        if (err?.error?.detail) {
            const d = err.error.detail;
            if (typeof d === 'object' && d !== null && d.detail === 'INVALID_TIMEZONE') {
                return this.translate.instant('APP_SETTINGS.TIMEZONE_INVALID');
            }
            if (Array.isArray(d)) {
                return d.map((e: any) => e.msg ?? JSON.stringify(e)).join(', ');
            }
            if (typeof d === 'string') {
                return d;
            }
            return JSON.stringify(d);
        }
        return err?.message ?? 'An unexpected error occurred.';
    }
}
