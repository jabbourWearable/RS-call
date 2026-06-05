import { inject, Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../../environments/environment';
import {
    OrgSettings,
    OrgSettingsUpdate,
    OrgPrompts,
    SaveOrgPromptsRequest,
} from './org-settings.models';

@Injectable({ providedIn: 'root' })
export class OrgSettingsService {
    private readonly http = inject(HttpClient);
    private readonly baseUrl = `${environment.apiUrl}/organizations/settings`;

    get(): Observable<OrgSettings> {
        return this.http.get<OrgSettings>(this.baseUrl);
    }

    update(payload: OrgSettingsUpdate): Observable<OrgSettings> {
        return this.http.patch<OrgSettings>(this.baseUrl, payload);
    }

    // ─── Org-level default AI prompts (owner-only, feature 035) ──────────────
    getPrompts(): Observable<OrgPrompts> {
        return this.http.get<OrgPrompts>(`${this.baseUrl}/prompts`);
    }

    savePrompts(payload: SaveOrgPromptsRequest): Observable<OrgPrompts> {
        return this.http.patch<OrgPrompts>(`${this.baseUrl}/prompts`, payload);
    }
}
