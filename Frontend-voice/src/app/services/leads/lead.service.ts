import { Injectable } from '@angular/core';
import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Observable, of, throwError } from 'rxjs';
import { catchError } from 'rxjs/operators';
import { environment } from '../../../environments/environment';
import {
    Lead,
    LeadBriefing,
    LeadCreateRequest,
    LeadUpdateRequest,
    LeadPreviewColumnsResponse,
    LeadUploadResponse,
    Paginated,
    ListLeadsParams,
} from './lead.models';

@Injectable({ providedIn: 'root' })
export class LeadService {

    private readonly base = `${environment.apiUrl}/leads`;

    constructor(private http: HttpClient) {}

    // ─── List (paginated, feature 023) ───────────────────────────────────────────

    /** List leads in one campaign, paginated. Canonical order: newest first. */
    listLeads(campaignId: string, params: ListLeadsParams = {}): Observable<Paginated<Lead>> {
        return this.http.get<Paginated<Lead>>(
            `${this.base}/${campaignId}`,
            { params: this.buildParams(params), withCredentials: true },
        );
    }

    /** List leads across all campaigns in the caller's org, paginated. */
    listAllLeads(params: ListLeadsParams = {}): Observable<Paginated<Lead>> {
        return this.http.get<Paginated<Lead>>(
            `${this.base}/`,
            { params: this.buildParams(params), withCredentials: true },
        );
    }

    private buildParams(p: ListLeadsParams): HttpParams {
        let hp = new HttpParams();
        if (p.all) {
            hp = hp.set('all', 'true');
        } else {
            if (typeof p.page === 'number') { hp = hp.set('page', String(p.page)); }
            if (typeof p.pageSize === 'number') { hp = hp.set('page_size', String(p.pageSize)); }
        }
        if (p.q && p.q.trim()) { hp = hp.set('q', p.q.trim()); }
        return hp;
    }

    // ─── Create ──────────────────────────────────────────────────────────────────

    createLead(campaignId: string, body: LeadCreateRequest): Observable<Lead> {
        return this.http.post<Lead>(`${this.base}/${campaignId}/create`, body, { withCredentials: true });
    }

    // ─── Update ──────────────────────────────────────────────────────────────────

    updateLead(campaignId: string, leadId: string, body: LeadUpdateRequest): Observable<Lead> {
        return this.http.patch<Lead>(`${this.base}/${campaignId}/${leadId}`, body, { withCredentials: true });
    }

    // ─── Delete ──────────────────────────────────────────────────────────────────

    deleteLead(campaignId: string, leadId: string): Observable<{ status: string; lead_id: string }> {
        return this.http.delete<{ status: string; lead_id: string }>(
            `${this.base}/${campaignId}/${leadId}`,
            { withCredentials: true }
        );
    }

    // ─── Preview Columns (before bulk upload) ────────────────────────────────────

    previewColumns(campaignId: string, file: File): Observable<LeadPreviewColumnsResponse> {
        const formData = new FormData();
        formData.append('file', file);
        return this.http.post<LeadPreviewColumnsResponse>(
            `${this.base}/${campaignId}/preview-columns`,
            formData,
            { withCredentials: true }
        );
    }

    // ─── Bulk Upload ─────────────────────────────────────────────────────────────

    bulkUpload(
        campaignId: string,
        file: File,
        phoneColumn: string,
        nameColumn?: string,
        emailColumn?: string
    ): Observable<LeadUploadResponse> {
        const formData = new FormData();
        formData.append('file', file);
        formData.append('phone_column', phoneColumn);
        if (nameColumn) { formData.append('name_column', nameColumn); }
        if (emailColumn) { formData.append('email_column', emailColumn); }
        return this.http.post<LeadUploadResponse>(
            `${this.base}/${campaignId}/upload`,
            formData,
            { withCredentials: true }
        );
    }

    // ─── Lead Briefing (AI summary of lead fields) ───────────────────────────────

    getLeadBriefing(leadId: string): Observable<LeadBriefing | null> {
        return this.http
            .get<LeadBriefing>(`${this.base}/${leadId}/briefing`, { withCredentials: true })
            .pipe(
                catchError((err: HttpErrorResponse) => {
                    if (err.status === 404) {
                        return of(null);
                    }
                    return throwError(() => err);
                }),
            );
    }

    createOrRegenerateLeadBriefing(leadId: string): Observable<LeadBriefing> {
        return this.http.post<LeadBriefing>(
            `${this.base}/${leadId}/briefing`,
            {},
            { withCredentials: true },
        );
    }
}
