import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, ReplaySubject, tap } from 'rxjs';
import { environment } from '../../../environments/environment';
import {
    Campaign,
    CampaignOverview,
    CampaignSettings,
    CampaignStats,
    CreateCampaignRequest,
    UpdateCampaignRequest,
    UpdateCampaignSettingsRequest,
    SavePromptsRequest,
    PromptTestRequest,
    PromptTestResponse,
} from './campaign.models';

@Injectable({ providedIn: 'root' })
export class CampaignService {

    private readonly base = `${environment.apiUrl}/campaigns`;
    private readonly leadMgmt = `${environment.apiUrl}/lead_management`;

    private _defaultPrompt$ = new ReplaySubject<{ default_prompt: string }>(1);
    private _defaultPromptLoaded = false;
    private _defaultBriefingPrompt$ = new ReplaySubject<{ default_prompt: string }>(1);
    private _defaultBriefingPromptLoaded = false;

    constructor(private http: HttpClient) {}

    // ─── List all campaigns with settings + stats (single request) ───────────────

    allOverviews(): Observable<CampaignOverview[]> {
        return this.http.get<CampaignOverview[]>(`${this.base}/all-overviews`, { withCredentials: true });
    }

    // ─── Single campaign overview (settings + full stats for ONE campaign) ───────
    // Backed by a 15-minute Redis cache (feature 021-redis-cache-and-lock) that
    // invalidates immediately on every campaign edit + every lead/call write
    // for this campaign, so the response is always fresh on the next request
    // after any relevant change.

    getOverview(campaignId: string): Observable<CampaignOverview> {
        return this.http.get<CampaignOverview>(
            `${this.base}/${campaignId}/overview`,
            { withCredentials: true },
        );
    }

    // ─── List (basic, no stats) ──────────────────────────────────────────────────

    list(): Observable<Campaign[]> {
        return this.http.get<Campaign[]>(`${this.base}/`, { withCredentials: true });
    }

    // ─── Get Single ──────────────────────────────────────────────────────────────

    getById(campaignId: string): Observable<Campaign> {
        return this.http.get<Campaign>(`${this.base}/${campaignId}`, { withCredentials: true });
    }

    // ─── Create ──────────────────────────────────────────────────────────────────

    create(body: CreateCampaignRequest): Observable<Campaign> {
        return this.http.post<Campaign>(`${this.base}/`, body, { withCredentials: true });
    }

    // ─── Update ──────────────────────────────────────────────────────────────────

    update(campaignId: string, body: UpdateCampaignRequest): Observable<Campaign> {
        return this.http.patch<Campaign>(`${this.base}/${campaignId}`, body, { withCredentials: true });
    }

    // ─── Update Settings ─────────────────────────────────────────────────────────

    updateSettings(campaignId: string, body: UpdateCampaignSettingsRequest): Observable<CampaignSettings> {
        return this.http.patch<CampaignSettings>(
            `${this.base}/${campaignId}/settings`,
            body,
            { withCredentials: true }
        );
    }

    // ─── Save / revert AI prompts (owner-only) ───────────────────────────────────
    // Owner-gated endpoint (feature 035-campaign-prompt-studio). The open
    // updateSettings() above no longer accepts prompt fields.

    savePrompts(campaignId: string, body: SavePromptsRequest): Observable<CampaignSettings> {
        return this.http.patch<CampaignSettings>(
            `${this.base}/${campaignId}/settings/prompts`,
            body,
            { withCredentials: true }
        );
    }

    // ─── Stateless prompt test (owner studio, feature 035 US3) ───────────────────
    // Runs a sandbox prompt against sample input; reads/writes no stored data.

    testPrompt(body: PromptTestRequest): Observable<PromptTestResponse> {
        return this.http.post<PromptTestResponse>(
            `${this.base}/prompt-test`,
            body,
            { withCredentials: true }
        );
    }

    // ─── Delete ──────────────────────────────────────────────────────────────────

    delete(campaignId: string): Observable<void> {
        return this.http.delete<void>(`${this.base}/${campaignId}`, { withCredentials: true });
    }

    // ─── Default Summary Prompt (cached for session) ──────────────────────────────

    getDefaultSummaryPrompt(): Observable<{ default_prompt: string }> {
        if (!this._defaultPromptLoaded) {
            this._defaultPromptLoaded = true;
            this.http
                .get<{ default_prompt: string }>(`${this.base}/summary-prompt/default`, { withCredentials: true })
                .pipe(tap(v => this._defaultPrompt$.next(v)))
                .subscribe({ error: () => { this._defaultPromptLoaded = false; } });
        }
        return this._defaultPrompt$.asObservable();
    }

    // ─── Default Briefing Prompt (cached for session) ────────────────────────────

    getDefaultBriefingPrompt(): Observable<{ default_prompt: string }> {
        if (!this._defaultBriefingPromptLoaded) {
            this._defaultBriefingPromptLoaded = true;
            this.http
                .get<{ default_prompt: string }>(`${this.base}/briefing-prompt/default`, { withCredentials: true })
                .pipe(tap(v => this._defaultBriefingPrompt$.next(v)))
                .subscribe({ error: () => { this._defaultBriefingPromptLoaded = false; } });
        }
        return this._defaultBriefingPrompt$.asObservable();
    }

    // ─── Stats (single campaign fallback) ────────────────────────────────────────

    getStats(campaignId: string): Observable<CampaignStats> {
        return this.http.get<CampaignStats>(
            `${this.leadMgmt}/${campaignId}/stats`,
            { withCredentials: true }
        );
    }
}
