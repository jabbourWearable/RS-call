import { Component, DestroyRef, OnInit, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { FileUploadModule } from '@iplab/ngx-file-upload';
import { TranslateModule, TranslateService } from '@ngx-translate/core';
import { BehaviorSubject, of } from 'rxjs';
import { catchError, debounceTime, distinctUntilChanged, switchMap, tap } from 'rxjs/operators';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

import { ContactService } from '../services/contacts/contact.service';
import {
    Contact,
    ContactCreateRequest,
    ContactUpdateRequest,
    ContactPreviewColumnsResponse,
    ContactUploadResponse,
    PageSizeChoice,
    Paginated,
    ListContactsParams,
    PAGE_SIZE_OPTIONS,
    DEFAULT_PAGE_SIZE,
    PAGE_SIZE_CAP,
} from '../services/contacts/contact.models';
import { DataCacheService } from '../services/data-cache/data-cache.service';

const LS_EXTRA_COLS_KEY = 'contacts_visible_extra_cols';
const LS_PAGE_SIZE_KEY  = 'kolligent.contacts.pageSize';

interface ContactFetchTrigger {
    page: number;
    pageSize: PageSizeChoice;
    q: string;
    nonce: number;
}

@Component({
    selector: 'app-contacts',
    imports: [RouterLink, CommonModule, FormsModule, FileUploadModule, TranslateModule],
    templateUrl: './contacts.component.html',
    styleUrl: './contacts.component.scss'
})
export class CContactsComponent implements OnInit {

    // ─── Server-driven list state (feature 023) ──────────────────────────────────

    pagedContacts: Contact[] = [];
    total = 0;
    truncated = false;

    pageSize: PageSizeChoice = this.readPersistedPageSize();
    currentPage = 1;
    searchQuery = '';

    readonly pageSizeOptions = PAGE_SIZE_OPTIONS;
    readonly pageSizeCap = PAGE_SIZE_CAP;

    isLoading = false;
    errorMessage = '';
    successMessage = '';

    private readonly trigger$ = new BehaviorSubject<ContactFetchTrigger | null>(null);
    private fetchNonce = 0;

    // ─── Extra Data Columns ───────────────────────────────────────────────────────

    private seenExtraKeys = new Set<string>();
    allExtraKeys: string[] = [];
    visibleExtraKeys: string[] = [];
    showColumnPicker = false;

    // ─── Single Contact Form Dialog (unchanged) ───────────────────────────────────

    showFormDialog = false;
    isEditMode = false;
    editingContactId: string | null = null;

    formData: ContactCreateRequest = { name: '', phone_number: '', email: '' };
    formExtraData: { key: string; value: string }[] = [];
    formErrors: { name?: string; email?: string } = {};
    formSubmitting = false;

    // ─── Upload Dialog (unchanged) ────────────────────────────────────────────────

    showUploadDialog = false;
    uploadStep: 1 | 2 = 1;

    selectedFile: File | null = null;
    fileError = '';
    previewData: ContactPreviewColumnsResponse | null = null;
    previewLoading = false;

    mappedNameColumn = '';
    mappedPhoneColumn = '';
    mappedEmailColumn = '';
    mappingError = '';
    uploadSubmitting = false;
    uploadResult: ContactUploadResponse | null = null;

    // ─── Delete Confirm ───────────────────────────────────────────────────────────

    showDeleteConfirm = false;
    deletingContactId: string | null = null;
    deleteSubmitting = false;

    private readonly destroyRef = inject(DestroyRef);
    private skipNextLoadingSpinner = false;

    private static readonly CONTACTS_CACHE_KEY = 'contacts-list:default';
    private static readonly CONTACTS_CACHE_TTL_MS = 2 * 60 * 1000;

    constructor(
        private contactService: ContactService,
        private translate: TranslateService,
        private dataCache: DataCacheService,
    ) {
        this.trigger$
            .pipe(
                debounceTime(120),
                distinctUntilChanged((a, b) =>
                    a !== null && b !== null
                    && a.page === b.page && a.pageSize === b.pageSize
                    && a.q === b.q && a.nonce === b.nonce,
                ),
                tap(() => {
                    if (!this.skipNextLoadingSpinner) { this.isLoading = true; }
                    this.skipNextLoadingSpinner = false;
                    this.errorMessage = '';
                }),
                switchMap((t) => {
                    if (t === null) { return of(null); }
                    const params = this.toParams(t);
                    return this.contactService.listContacts(params).pipe(
                        catchError((err) => {
                            this.errorMessage = this.extractError(err);
                            this.isLoading = false;
                            return of(null);
                        }),
                    );
                }),
                takeUntilDestroyed(this.destroyRef),
            )
            .subscribe((res: Paginated<Contact> | null) => {
                if (res === null) { return; }
                if (this.currentPage === 1 && this.pageSize === DEFAULT_PAGE_SIZE && !this.searchQuery) {
                    this.dataCache.set(CContactsComponent.CONTACTS_CACHE_KEY, res, CContactsComponent.CONTACTS_CACHE_TTL_MS);
                }
                this.applyPage(res);
                this.isLoading = false;
            });
    }

    ngOnInit(): void {
        const cached = this.dataCache.get<Paginated<Contact>>(
            CContactsComponent.CONTACTS_CACHE_KEY,
            CContactsComponent.CONTACTS_CACHE_TTL_MS,
        );
        if (cached) {
            this.applyPage(cached);
            this.skipNextLoadingSpinner = true;
        }
        this.fetch();
    }

    // ─── Triggers ────────────────────────────────────────────────────────────────

    onSearch(): void {
        this.currentPage = 1;
        this.fetch();
    }

    onPageSizeChange(choice: PageSizeChoice | string): void {
        const next: PageSizeChoice = choice === 'all'
            ? 'all'
            : (Number(choice) as PageSizeChoice);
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

    private refresh(): void {
        this.fetchNonce += 1;
        this.fetch();
    }

    private fetch(): void {
        this.trigger$.next({
            page: this.currentPage,
            pageSize: this.pageSize,
            q: this.searchQuery,
            nonce: this.fetchNonce,
        });
    }

    private toParams(t: ContactFetchTrigger): ListContactsParams {
        const params: ListContactsParams = {};
        if (t.pageSize === 'all') {
            params.all = true;
        } else {
            params.page = t.page;
            params.pageSize = t.pageSize;
        }
        if (t.q && t.q.trim()) { params.q = t.q.trim(); }
        return params;
    }

    private applyPage(res: Paginated<Contact>): void {
        this.pagedContacts = res.items;
        this.total = res.total;
        this.truncated = res.truncated;
        this.currentPage = res.page;
        this.computeExtraKeys();
    }

    get totalPages(): number {
        if (this.pageSize === 'all') { return 1; }
        const size = this.pageSize;
        return Math.max(1, Math.ceil(this.total / size));
    }

    get pageWindow(): number[] {
        const total = this.totalPages;
        if (total <= 7) { return Array.from({ length: total }, (_, i) => i + 1); }
        const cur = this.currentPage;
        const set = new Set<number>([1, 2, total - 1, total, cur - 1, cur, cur + 1]);
        return Array.from(set).filter(n => n >= 1 && n <= total).sort((a, b) => a - b);
    }

    // ─── Extra Data Column Management ────────────────────────────────────────────

    private computeExtraKeys(): void {
        this.pagedContacts.forEach(c => {
            if (c.extra_data) { Object.keys(c.extra_data).forEach(k => this.seenExtraKeys.add(k)); }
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

    getExtraValue(contact: Contact, key: string): string {
        const val = contact.extra_data?.[key];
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
        this.editingContactId = null;
        this.formData = { name: '', phone_number: '', email: '' };
        this.formExtraData = [];
        this.formErrors = {};
        this.successMessage = '';
        this.showFormDialog = true;
    }

    openEditDialog(contact: Contact): void {
        this.isEditMode = true;
        this.editingContactId = contact.contact_id;
        this.formData = {
            name: contact.name,
            phone_number: contact.phone_number ?? '',
            email: contact.email ?? '',
        };
        this.formExtraData = contact.extra_data
            ? Object.entries(contact.extra_data).map(([key, value]) => ({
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

    validateForm(): boolean {
        this.formErrors = {};
        if (!this.formData.name || !this.formData.name.trim()) {
            this.formErrors.name = this.translate.instant('CONTACTS.ERROR_NAME_REQUIRED');
        }
        if (this.formData.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(this.formData.email)) {
            this.formErrors.email = this.translate.instant('CONTACTS.ERROR_EMAIL_INVALID');
        }
        return Object.keys(this.formErrors).length === 0;
    }

    submitForm(): void {
        if (!this.validateForm()) { return; }
        this.formSubmitting = true;
        this.successMessage = '';
        this.errorMessage = '';

        const extraData = this.buildExtraData();
        const payload: ContactCreateRequest = {
            name: this.formData.name.trim(),
            ...(this.formData.phone_number?.trim() ? { phone_number: this.formData.phone_number.trim() } : {}),
            ...(this.formData.email?.trim() ? { email: this.formData.email.trim() } : {}),
            ...(extraData ? { extra_data: extraData } : {}),
        };

        if (this.isEditMode && this.editingContactId) {
            const updatePayload: ContactUpdateRequest = payload;
            this.contactService.updateContact(this.editingContactId, updatePayload).subscribe({
                next: () => {
                    this.successMessage = this.translate.instant('CONTACTS.SUCCESS_UPDATED');
                    this.formSubmitting = false;
                    this.showFormDialog = false;
                    this.refresh();
                },
                error: (err) => { this.errorMessage = this.extractError(err); this.formSubmitting = false; },
            });
        } else {
            this.contactService.createContact(payload).subscribe({
                next: () => {
                    this.dataCache.delete('dashboard:overview');
                    this.successMessage = this.translate.instant('CONTACTS.SUCCESS_CREATED');
                    this.formSubmitting = false;
                    this.showFormDialog = false;
                    this.currentPage = 1;
                    this.refresh();
                },
                error: (err) => { this.errorMessage = this.extractError(err); this.formSubmitting = false; },
            });
        }
    }

    // ─── Delete ───────────────────────────────────────────────────────────────────

    confirmDelete(contactId: string): void {
        this.deletingContactId = contactId;
        this.showDeleteConfirm = true;
    }

    cancelDelete(): void {
        this.showDeleteConfirm = false;
        this.deletingContactId = null;
    }

    executeDelete(): void {
        if (!this.deletingContactId) { return; }
        this.deleteSubmitting = true;
        this.contactService.deleteContact(this.deletingContactId).subscribe({
            next: () => {
                this.dataCache.delete('dashboard:overview');
                this.successMessage = this.translate.instant('CONTACTS.SUCCESS_DELETED');
                this.showDeleteConfirm = false;
                this.deletingContactId = null;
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
        this.selectedFile = null;
        this.fileError = '';
        this.previewData = null;
        this.mappedNameColumn = '';
        this.mappedPhoneColumn = '';
        this.mappedEmailColumn = '';
        this.mappingError = '';
        this.uploadResult = null;
        this.successMessage = '';
        this.showColumnPicker = false;
    }

    closeUploadDialog(): void {
        this.showUploadDialog = false;
    }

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
        this.previewLoading = true;
        this.fileError = '';
        this.contactService.previewColumns(this.selectedFile).subscribe({
            next: (data) => {
                this.previewData = data;
                this.previewLoading = false;
                this.uploadStep = 2;
            },
            error: (err) => {
                this.fileError = this.extractError(err);
                this.previewLoading = false;
            },
        });
    }

    submitUpload(): void {
        this.mappingError = '';
        if (!this.mappedNameColumn) {
            this.mappingError = this.translate.instant('CONTACTS.ERROR_NAME_COL_REQUIRED');
            return;
        }
        if (!this.selectedFile) { return; }
        this.uploadSubmitting = true;
        this.contactService.bulkUpload(
            this.selectedFile,
            this.mappedNameColumn,
            this.mappedPhoneColumn || undefined,
            this.mappedEmailColumn || undefined,
        ).subscribe({
            next: (result) => {
                this.uploadResult = result;
                this.uploadSubmitting = false;
                this.currentPage = 1;
                this.refresh();
            },
            error: (err) => {
                this.mappingError = this.extractError(err);
                this.uploadSubmitting = false;
            },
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

    dismissMessages(): void {
        this.successMessage = '';
        this.errorMessage = '';
    }
}
