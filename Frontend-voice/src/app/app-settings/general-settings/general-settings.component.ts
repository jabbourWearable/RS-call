import { Component, OnInit, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule, TranslateService } from '@ngx-translate/core';

import { environment } from '../../../environments/environment';
import { AuthService } from '../../services/auth/auth.service';
import { OrgSettingsService } from '../../services/org-settings/org-settings.service';
import { BUSINESS_TYPES, BusinessType, OrgSettings } from '../../services/org-settings/org-settings.models';
import { TimezoneService } from '../../services/timezone/timezone.service';
import { WhatsappLinkService } from '../../services/whatsapp/whatsapp-link.service';

@Component({
    selector: 'app-general-settings',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslateModule],
    templateUrl: './general-settings.component.html',
    styleUrl: './general-settings.component.scss',
})
export class GeneralSettingsComponent implements OnInit {
    private readonly orgSettingsService = inject(OrgSettingsService);
    private readonly authService = inject(AuthService);
    private readonly whatsapp = inject(WhatsappLinkService);
    private readonly translate = inject(TranslateService);
    private readonly timezoneService = inject(TimezoneService);

    settings: OrgSettings | null = null;
    isLoading = false;
    errorMessage = '';
    successMessage = '';

    isEditing = false;
    editOrgName = '';
    editBusType: BusinessType = 'other';
    editTimezone = '';

    /** Selectable business types (feature 036) + their i18n label keys. */
    readonly businessTypes = BUSINESS_TYPES;

    businessTypeLabel(value: string | null | undefined): string {
        switch (value) {
            case 'agency':
                return 'APP_SETTINGS.BUS_TYPE_AGENCY';
            case 'real_estate':
                return 'APP_SETTINGS.BUS_TYPE_REAL_ESTATE';
            default:
                return 'APP_SETTINGS.BUS_TYPE_OTHER';
        }
    }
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

    ngOnInit(): void {
        this.loadSettings();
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
        this.editBusType = this.settings.bus_type ?? 'other';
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
                bus_type: this.editBusType,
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
