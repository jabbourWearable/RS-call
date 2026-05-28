import { Component, DestroyRef, OnInit, inject } from '@angular/core';
import { RouterLink, ActivatedRoute } from '@angular/router';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule, TranslateService } from '@ngx-translate/core';
import { FlatpickrDateDirective } from '../common/flatpickr-date.directive';
import { BehaviorSubject, of } from 'rxjs';
import { catchError, debounceTime, distinctUntilChanged, switchMap, tap } from 'rxjs/operators';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

import { LeadService } from '../services/leads/lead.service';
import { CampaignService } from '../services/campaigns/campaign.service';
import { Campaign } from '../services/campaigns/campaign.models';
import {
    Lead,
    LeadCreateRequest,
    LeadUpdateRequest,
    LeadPreviewColumnsResponse,
    LeadUploadResponse,
    PageSizeChoice,
    Paginated,
    ListLeadsParams,
    PAGE_SIZE_OPTIONS,
    DEFAULT_PAGE_SIZE,
    PAGE_SIZE_CAP,
} from '../services/leads/lead.models';
import { DataCacheService } from '../services/data-cache/data-cache.service';

const LS_EXTRA_COLS_KEY = 'leads_visible_extra_cols';
const LS_PAGE_SIZE_KEY  = 'kolligent.leads.pageSize';

/** Map Hebrew backend status values → i18n translation keys */
export const STATUS_I18N_KEY: Record<string, string> = {
    'ממתין':       'LEADS.STATUS_WAITING',
    'ענה':         'LEADS.STATUS_ANSWERED',
    'לא ענה':      'LEADS.STATUS_NO_ANSWER',
    'לא רלוונטי':  'LEADS.STATUS_NOT_RELEVANT',
    'עסקה נסגרה':  'LEADS.STATUS_DEAL_CLOSED',
    'פולו אפ':     'LEADS.STATUS_FOLLOW_UP',
    'אל תתקשר':    'LEADS.STATUS_DO_NOT_CALL',
};

/** Tailwind badge classes per status */
export const STATUS_BADGE_CLASS: Record<string, string> = {
    'ממתין':       'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-400',
    'ענה':         'bg-blue-100 text-blue-700 dark:bg-blue-900/20 dark:text-blue-400',
    'לא ענה':      'bg-orange-100 text-orange-700 dark:bg-orange-900/20 dark:text-orange-400',
    'לא רלוונטי':  'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-400',
    'עסקה נסגרה':  'bg-green-100 text-green-700 dark:bg-green-900/20 dark:text-green-400',
    'פולו אפ':     'bg-orange-100 text-orange-700 dark:bg-orange-900/20 dark:text-orange-400',
    'אל תתקשר':    'bg-red-100 text-red-700 dark:bg-red-900/20 dark:text-red-400',
};

interface LeadFetchTrigger {
    campaignId: string;       // "all" or a real id
    page: number;
    pageSize: PageSizeChoice;
    q: string;
    nonce: number;            // bump to force a re-fetch (e.g. after create/delete)
}

@Component({
    selector: 'app-leads',
    imports: [RouterLink, CommonModule, FormsModule, TranslateModule, FlatpickrDateDirective],
    templateUrl: './leads.component.html',
    styleUrl: './leads.component.scss'
})
export class CLeadsComponent implements OnInit {

    // ─── Campaigns ───────────────────────────────────────────────────────────────

    campaigns: Campaign[] = [];
    selectedCampaignId = 'all';

    // ─── Server-driven list state (feature 023) ──────────────────────────────────

    /** Visible page of leads, enriched with campaign_name for the "all campaigns" view. */
    pagedLeads: Lead[] = [];
    /** True total for the current scope + search filter (independent of page / cap). */
    total = 0;
    /** True when "All" requested AND total > 1000. Drives the truncation banner. */
    truncated = false;

    pageSize: PageSizeChoice = this.readPersistedPageSize();
    currentPage = 1;
    searchQuery = '';

    readonly pageSizeOptions = PAGE_SIZE_OPTIONS;
    readonly pageSizeCap = PAGE_SIZE_CAP;

    isLoading = false;
    errorMessage = '';
    successMessage = '';

    /** Unified fetch trigger — every state change pushes here; switchMap cancels stale requests. */
    private readonly trigger$ = new BehaviorSubject<LeadFetchTrigger | null>(null);
    private fetchNonce = 0;

    /** Union of extra_data keys seen across all pages this session — keeps column picker stable. */
    private seenExtraKeys = new Set<string>();
    allExtraKeys: string[] = [];
    visibleExtraKeys: string[] = [];
    showColumnPicker = false;

    // ─── Status helpers (exposed for template) ───────────────────────────────────

    readonly statusI18n = STATUS_I18N_KEY;
    readonly statusBadge = STATUS_BADGE_CLASS;

    // ─── Single Lead Form Dialog (unchanged) ─────────────────────────────────────

    showFormDialog = false;
    isEditMode = false;
    editingLeadId: string | null = null;
    editingLeadCampaignId: string | null = null;

    formData: LeadCreateRequest & { status?: string; follow_up_date?: string } = {
        phone_number: '',
        name: '',
        email: '',
        status: '',
        follow_up_date: '',
    };
    formCampaignId = '';
    formExtraData: { key: string; value: string }[] = [];
    formErrors: { phone_number?: string; email?: string; campaign?: string } = {};
    formSubmitting = false;
    formStatusOptions: string[] = ['ממתין', 'ענה', 'לא רלוונטי', 'עסקה נסגרה', 'פולו אפ', 'אל תתקשר'];

    // ─── Upload Dialog (unchanged) ───────────────────────────────────────────────

    showUploadDialog = false;
    uploadStep: 1 | 2 = 1;
    uploadCampaignId = '';

    selectedFile: File | null = null;
    fileError = '';
    previewData: LeadPreviewColumnsResponse | null = null;
    previewLoading = false;

    mappedPhoneColumn = '';
    mappedNameColumn = '';
    mappedEmailColumn = '';
    mappingError = '';
    uploadSubmitting = false;
    uploadResult: LeadUploadResponse | null = null;

    // ─── Delete Confirm (unchanged) ──────────────────────────────────────────────

    showDeleteConfirm = false;
    deletingLeadId: string | null = null;
    deletingLeadCampaignId: string | null = null;
    deleteSubmitting = false;

    private readonly destroyRef = inject(DestroyRef);
    private skipNextLoadingSpinner = false;

    private static readonly CAMPAIGNS_CACHE_KEY = 'leads-campaigns';
    private static readonly CAMPAIGNS_CACHE_TTL_MS = 5 * 60 * 1000;
    private static readonly LEADS_CACHE_TTL_MS = 5 * 60 * 1000;

    private leadsCacheKey(): string {
        return `leads-list:${this.selectedCampaignId}:default`;
    }

    constructor(
        private leadService: LeadService,
        private campaignService: CampaignService,
        private translate: TranslateService,
        private route: ActivatedRoute,
        private dataCache: DataCacheService,
    ) {
        // Wire the fetch pipeline once. Every component state change that affects the visible
        // page (campaign change / search / page change / page-size change) pushes a new trigger
        // value. switchMap cancels any previous in-flight request — only the most recent one
        // updates pagedLeads (FR-011, race-safe).
        this.trigger$
            .pipe(
                debounceTime(120),
                distinctUntilChanged((a, b) =>
                    a !== null && b !== null
                    && a.campaignId === b.campaignId && a.page === b.page
                    && a.pageSize === b.pageSize && a.q === b.q && a.nonce === b.nonce,
                ),
                tap(() => {
                    if (!this.skipNextLoadingSpinner) { this.isLoading = true; }
                    this.skipNextLoadingSpinner = false;
                    this.errorMessage = '';
                }),
                switchMap((t) => {
                    if (t === null) { return of(null); }
                    const params = this.toParams(t);
                    const obs = t.campaignId === 'all'
                        ? this.leadService.listAllLeads(params)
                        : this.leadService.listLeads(t.campaignId, params);
                    return obs.pipe(
                        catchError((err) => {
                            this.errorMessage = this.extractError(err);
                            this.isLoading = false;
                            // Returning null preserves the previously rendered rows per FR-012.
                            return of(null);
                        }),
                    );
                }),
                takeUntilDestroyed(this.destroyRef),
            )
            .subscribe((res: Paginated<Lead> | null) => {
                if (res === null) { return; }
                if (this.currentPage === 1 && this.pageSize === DEFAULT_PAGE_SIZE && !this.searchQuery) {
                    this.dataCache.set(this.leadsCacheKey(), res, CLeadsComponent.LEADS_CACHE_TTL_MS);
                }
                this.applyPage(res);
                this.isLoading = false;
            });
    }

    ngOnInit(): void {
        // Read query params from campaigns page navigation (?campaign=xxx&import=true)
        const qp = this.route.snapshot.queryParamMap;
        const preselectedCampaign = qp.get('campaign');
        const openImport = qp.get('import') === 'true';
        this.loadCampaigns(preselectedCampaign, openImport);
    }

    // ─── Bootstrap: campaigns then first page ────────────────────────────────────

    loadCampaigns(preselectedCampaignId?: string | null, openImport = false): void {
        this.errorMessage = '';

        const cachedCampaigns = this.dataCache.get<Campaign[]>(
            CLeadsComponent.CAMPAIGNS_CACHE_KEY,
            CLeadsComponent.CAMPAIGNS_CACHE_TTL_MS,
        );

        if (cachedCampaigns) {
            this.campaigns = cachedCampaigns;
            if (preselectedCampaignId && this.campaigns.some(c => c.campaign_id === preselectedCampaignId)) {
                this.selectedCampaignId = preselectedCampaignId;
            }
            const cachedLeads = this.dataCache.get<Paginated<Lead>>(
                this.leadsCacheKey(),
                CLeadsComponent.LEADS_CACHE_TTL_MS,
            );
            if (cachedLeads) {
                this.applyPage(cachedLeads);
                this.skipNextLoadingSpinner = true;
            }
            this.fetch();
            if (openImport) { setTimeout(() => this.openUploadDialog(), 100); }
        } else {
            this.isLoading = true;
        }

        // Always revalidate campaigns in background (stale-while-revalidate).
        this.campaignService.list().subscribe({
            next: (campaigns) => {
                this.campaigns = campaigns;
                this.dataCache.set(CLeadsComponent.CAMPAIGNS_CACHE_KEY, campaigns, CLeadsComponent.CAMPAIGNS_CACHE_TTL_MS);
                if (!cachedCampaigns) {
                    if (preselectedCampaignId && this.campaigns.some(c => c.campaign_id === preselectedCampaignId)) {
                        this.selectedCampaignId = preselectedCampaignId;
                    }
                    this.fetch();
                    if (openImport) { setTimeout(() => this.openUploadDialog(), 100); }
                }
            },
            error: (err) => {
                this.errorMessage = this.extractError(err);
                this.isLoading = false;
            },
        });
    }

    onCampaignChange(): void {
        this.currentPage = 1;
        this.fetch();
    }

    onSearch(): void {
        this.currentPage = 1;
        this.fetch();
    }

    onPageSizeChange(choice: PageSizeChoice | string): void {
        // The native <select> binds via [(ngModel)] which may give us a string; coerce.
        const next: PageSizeChoice = choice === 'all'
            ? 'all'
            : (Number(choice) as PageSizeChoice);

        // Preserve the user's place: figure out the row index of the first row currently visible,
        // then re-aim the page number under the new size so that same row stays in view (FR-006).
        const oldSize = this.pageSize === 'all' ? PAGE_SIZE_CAP : this.pageSize;
        const firstVisibleIndex = (this.currentPage - 1) * oldSize;

        this.pageSize = next;
        this.persistPageSize();

        if (next === 'all') {
            this.currentPage = 1;
        } else {
            this.currentPage = Math.max(1, Math.floor(firstVisibleIndex / next) + 1);
        }
        this.fetch();
    }

    goToPage(page: number): void {
        if (page < 1 || page > this.totalPages) { return; }
        this.currentPage = page;
        this.fetch();
    }

    /** Force a fresh fetch (after create/edit/delete). */
    private refresh(): void {
        this.fetchNonce += 1;
        this.fetch();
    }

    private fetch(): void {
        this.trigger$.next({
            campaignId: this.selectedCampaignId,
            page: this.currentPage,
            pageSize: this.pageSize,
            q: this.searchQuery,
            nonce: this.fetchNonce,
        });
    }

    private toParams(t: LeadFetchTrigger): ListLeadsParams {
        const params: ListLeadsParams = {};
        if (t.pageSize === 'all') {
            params.all = true;
        } else {
            params.page = t.page;
            params.pageSize = t.pageSize;
        }
        if (t.q && t.q.trim()) { params.q = t.q.trim(); }
        return params;
    }

    private applyPage(res: Paginated<Lead>): void {
        // Enrich each lead with its campaign_name from the locally cached campaign list.
        const byId = new Map(this.campaigns.map(c => [c.campaign_id, c.name] as const));
        this.pagedLeads = res.items.map(l => ({
            ...l,
            campaign_name: byId.get(l.campaign_id) ?? l.campaign_name ?? null,
        }));
        this.total = res.total;
        this.truncated = res.truncated;

        // If the server clamped us to a smaller page than we asked for (e.g. data shrank),
        // keep currentPage in sync. (Server snaps to a valid page; we trust it.)
        this.currentPage = res.page;

        this.computeExtraKeys();
    }

    // ─── Derived getters ─────────────────────────────────────────────────────────

    get totalPages(): number {
        if (this.pageSize === 'all') { return 1; }
        const size = this.pageSize;
        return Math.max(1, Math.ceil(this.total / size));
    }

    /** Compact page-number window for the pager — avoids rendering 200 buttons on big lists. */
    get pageWindow(): number[] {
        const total = this.totalPages;
        if (total <= 7) { return Array.from({ length: total }, (_, i) => i + 1); }
        const cur = this.currentPage;
        const set = new Set<number>([1, 2, total - 1, total, cur - 1, cur, cur + 1]);
        return Array.from(set).filter(n => n >= 1 && n <= total).sort((a, b) => a - b);
    }

    // ─── Extra Data Column Management ────────────────────────────────────────────

    private computeExtraKeys(): void {
        this.pagedLeads.forEach(l => {
            if (l.extra_data) { Object.keys(l.extra_data).forEach(k => this.seenExtraKeys.add(k)); }
        });
        this.allExtraKeys = Array.from(this.seenExtraKeys).sort();
        const saved = this.loadPersistedCols();
        this.visibleExtraKeys = saved.filter(k => this.seenExtraKeys.has(k));
    }

    isExtraKeyVisible(key: string): boolean { return this.visibleExtraKeys.includes(key); }

    toggleExtraColumn(key: string): void {
        if (this.isExtraKeyVisible(key)) {
            this.visibleExtraKeys = this.visibleExtraKeys.filter(k => k !== key);
        } else {
            this.visibleExtraKeys = [...this.visibleExtraKeys, key];
        }
        this.persistCols();
    }

    getExtraValue(lead: Lead, key: string): string {
        const val = lead.extra_data?.[key];
        if (val === null || val === undefined) { return '—'; }
        return typeof val === 'object' ? JSON.stringify(val) : String(val);
    }

    private persistCols(): void {
        try { localStorage.setItem(LS_EXTRA_COLS_KEY, JSON.stringify(this.visibleExtraKeys)); } catch {}
    }
    private loadPersistedCols(): string[] {
        try { return JSON.parse(localStorage.getItem(LS_EXTRA_COLS_KEY) ?? '[]'); } catch { return []; }
    }

    private readPersistedPageSize(): PageSizeChoice {
        try {
            const raw = localStorage.getItem(LS_PAGE_SIZE_KEY);
            if (raw === 'all') { return 'all'; }
            const n = Number(raw);
            if (n === 10 || n === 50 || n === 100) { return n; }
        } catch {}
        return DEFAULT_PAGE_SIZE;
    }
    private persistPageSize(): void {
        try { localStorage.setItem(LS_PAGE_SIZE_KEY, String(this.pageSize)); } catch {}
    }

    // ─── Form Dialog ──────────────────────────────────────────────────────────────

    openAddDialog(): void {
        this.isEditMode = false;
        this.editingLeadId = null;
        this.editingLeadCampaignId = null;
        this.formCampaignId = this.selectedCampaignId !== 'all'
            ? this.selectedCampaignId
            : (this.campaigns[0]?.campaign_id ?? '');
        this.formData = { phone_number: '', name: '', email: '', status: 'ממתין', follow_up_date: '' };
        this.formExtraData = [];
        this.formErrors = {};
        this.successMessage = '';
        this.formStatusOptions = ['ממתין', 'ענה', 'לא רלוונטי', 'עסקה נסגרה', 'פולו אפ', 'אל תתקשר'];
        this.showFormDialog = true;
    }

    openEditDialog(lead: Lead): void {
        this.isEditMode = true;
        this.editingLeadId = lead.lead_id;
        this.editingLeadCampaignId = lead.campaign_id;
        this.formCampaignId = lead.campaign_id;
        this.formData = {
            phone_number: lead.phone_number ?? '',
            name: lead.name ?? '',
            email: lead.email ?? '',
            status: lead.status.current,
            follow_up_date: lead.follow_up_date ? lead.follow_up_date.substring(0, 16) : '',
        };
        this.formStatusOptions = lead.status.options;
        this.formExtraData = lead.extra_data
            ? Object.entries(lead.extra_data).map(([key, value]) => ({
                key,
                value: value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value)
              }))
            : [];
        this.formErrors = {};
        this.successMessage = '';
        this.showFormDialog = true;
    }

    closeFormDialog(): void {
        this.showFormDialog = false;
        this.formErrors = {};
    }

    addExtraField(): void { this.formExtraData.push({ key: '', value: '' }); }
    removeExtraField(index: number): void { this.formExtraData.splice(index, 1); }

    private buildExtraData(): Record<string, unknown> | undefined {
        const filtered = this.formExtraData.filter(row => row.key.trim());
        if (filtered.length === 0) { return undefined; }
        const result: Record<string, unknown> = {};
        filtered.forEach(row => {
            const v = row.value.trim();
            if (v === 'true') { result[row.key.trim()] = true; }
            else if (v === 'false') { result[row.key.trim()] = false; }
            else if (v !== '' && !isNaN(Number(v))) { result[row.key.trim()] = Number(v); }
            else { result[row.key.trim()] = v; }
        });
        return result;
    }

    get showFollowUpDate(): boolean { return this.formData.status === 'פולו אפ'; }

    validateForm(): boolean {
        this.formErrors = {};
        if (!this.isEditMode && !this.formData.phone_number?.trim()) {
            this.formErrors.phone_number = this.translate.instant('LEADS.ERROR_PHONE_REQUIRED');
        }
        if (this.formData.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(this.formData.email)) {
            this.formErrors.email = this.translate.instant('LEADS.ERROR_EMAIL_INVALID');
        }
        if (!this.formCampaignId) {
            this.formErrors.campaign = this.translate.instant('LEADS.ERROR_CAMPAIGN_REQUIRED');
        }
        return Object.keys(this.formErrors).length === 0;
    }

    submitForm(): void {
        if (!this.validateForm()) { return; }
        this.formSubmitting = true;
        this.successMessage = '';
        this.errorMessage = '';
        const extraData = this.buildExtraData();

        if (this.isEditMode && this.editingLeadId && this.editingLeadCampaignId) {
            const payload: LeadUpdateRequest = {
                ...(this.formData.phone_number?.trim() ? { phone_number: this.formData.phone_number.trim() } : {}),
                ...(this.formData.name?.trim() ? { name: this.formData.name.trim() } : {}),
                ...(this.formData.email?.trim() ? { email: this.formData.email.trim() } : {}),
                ...(this.formData.status ? { status: this.formData.status } : {}),
                follow_up_date: this.formData.status === 'פולו אפ' && this.formData.follow_up_date
                    ? this.formData.follow_up_date : null,
                ...(extraData ? { extra_data: extraData } : {}),
            };
            this.leadService.updateLead(this.editingLeadCampaignId, this.editingLeadId, payload).subscribe({
                next: () => {
                    this.successMessage = this.translate.instant('LEADS.SUCCESS_UPDATED');
                    this.formSubmitting = false;
                    this.showFormDialog = false;
                    this.refresh();
                },
                error: (err) => { this.errorMessage = this.extractError(err); this.formSubmitting = false; },
            });
        } else {
            const payload: LeadCreateRequest = {
                phone_number: this.formData.phone_number!.trim(),
                ...(this.formData.name?.trim() ? { name: this.formData.name.trim() } : {}),
                ...(this.formData.email?.trim() ? { email: this.formData.email.trim() } : {}),
                ...(extraData ? { extra_data: extraData } : {}),
            };
            this.leadService.createLead(this.formCampaignId, payload).subscribe({
                next: () => {
                    this.successMessage = this.translate.instant('LEADS.SUCCESS_CREATED');
                    this.formSubmitting = false;
                    this.showFormDialog = false;
                    this.currentPage = 1; // newest-first → land on page 1
                    this.dataCache.delete('dashboard:overview');
                    this.refresh();
                },
                error: (err) => { this.errorMessage = this.extractError(err); this.formSubmitting = false; },
            });
        }
    }

    // ─── Delete ───────────────────────────────────────────────────────────────────

    confirmDelete(lead: Lead): void {
        this.deletingLeadId = lead.lead_id;
        this.deletingLeadCampaignId = lead.campaign_id;
        this.showDeleteConfirm = true;
    }

    cancelDelete(): void {
        this.showDeleteConfirm = false;
        this.deletingLeadId = null;
        this.deletingLeadCampaignId = null;
    }

    executeDelete(): void {
        if (!this.deletingLeadId || !this.deletingLeadCampaignId) { return; }
        this.deleteSubmitting = true;
        this.leadService.deleteLead(this.deletingLeadCampaignId, this.deletingLeadId).subscribe({
            next: () => {
                this.dataCache.delete('dashboard:overview');
                this.successMessage = this.translate.instant('LEADS.SUCCESS_DELETED');
                this.showDeleteConfirm = false;
                this.deletingLeadId = null;
                this.deletingLeadCampaignId = null;
                this.deleteSubmitting = false;
                this.refresh();
            },
            error: (err) => {
                this.errorMessage = this.extractError(err);
                this.showDeleteConfirm = false;
                this.deleteSubmitting = false;
            },
        });
    }

    // ─── Upload Dialog (unchanged) ────────────────────────────────────────────────

    openUploadDialog(): void {
        this.showUploadDialog = true;
        this.uploadStep = 1;
        this.uploadCampaignId = this.selectedCampaignId !== 'all'
            ? this.selectedCampaignId
            : (this.campaigns[0]?.campaign_id ?? '');
        this.selectedFile = null;
        this.fileError = '';
        this.previewData = null;
        this.mappedPhoneColumn = '';
        this.mappedNameColumn = '';
        this.mappedEmailColumn = '';
        this.mappingError = '';
        this.uploadResult = null;
        this.successMessage = '';
        this.showColumnPicker = false;
    }

    closeUploadDialog(): void { this.showUploadDialog = false; }

    onFileSelected(event: Event): void {
        const input = event.target as HTMLInputElement;
        const file = input.files?.[0] ?? null;
        this.fileError = '';
        if (!file) { this.selectedFile = null; return; }
        const allowed = ['text/csv', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/vnd.ms-excel'];
        if (!allowed.includes(file.type) && !file.name.match(/\.(csv|xlsx|xls)$/i)) {
            this.fileError = 'Only CSV or Excel files are allowed.';
            this.selectedFile = null;
            return;
        }
        this.selectedFile = file;
    }

    previewFile(): void {
        if (!this.selectedFile) { this.fileError = 'Please select a file.'; return; }
        if (!this.uploadCampaignId) { this.fileError = this.translate.instant('LEADS.ERROR_CAMPAIGN_REQUIRED'); return; }
        this.previewLoading = true;
        this.fileError = '';
        this.leadService.previewColumns(this.uploadCampaignId, this.selectedFile).subscribe({
            next: (data) => { this.previewData = data; this.previewLoading = false; this.uploadStep = 2; },
            error: (err) => { this.fileError = this.extractError(err); this.previewLoading = false; },
        });
    }

    submitUpload(): void {
        this.mappingError = '';
        if (!this.mappedPhoneColumn) {
            this.mappingError = this.translate.instant('LEADS.ERROR_PHONE_COL_REQUIRED');
            return;
        }
        if (!this.selectedFile) { return; }
        this.uploadSubmitting = true;
        this.leadService.bulkUpload(
            this.uploadCampaignId, this.selectedFile, this.mappedPhoneColumn,
            this.mappedNameColumn || undefined, this.mappedEmailColumn || undefined,
        ).subscribe({
            next: (result) => {
                this.uploadResult = result;
                this.uploadSubmitting = false;
                this.currentPage = 1;
                this.refresh();
            },
            error: (err) => { this.mappingError = this.extractError(err); this.uploadSubmitting = false; },
        });
    }

    // ─── Helpers ──────────────────────────────────────────────────────────────────

    private extractError(err: any): string {
        if (err?.error?.detail) {
            if (Array.isArray(err.error.detail)) {
                return err.error.detail.map((e: any) => e.msg ?? JSON.stringify(e)).join(', ');
            }
            return err.error.detail;
        }
        return err?.message ?? 'An unexpected error occurred.';
    }

    dismissMessages(): void { this.successMessage = ''; this.errorMessage = ''; }

    getCampaignName(campaignId: string): string {
        return this.campaigns.find(c => c.campaign_id === campaignId)?.name ?? campaignId;
    }
}
