import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { environment } from '../../../environments/environment';
import {
    ExternalMeetingInput,
    MeetingDeleteInput,
    MeetingFormInput,
    ScheduledMeetingsParams,
    ScheduledMeetingsResponse,
} from './scheduled-meetings.models';

@Injectable({ providedIn: 'root' })
export class ScheduledMeetingsService {
    private readonly base = `${environment.apiUrl}/scheduled-meetings`;
    private readonly leadMgmt = `${environment.apiUrl}/lead_management`;

    constructor(private http: HttpClient) {}

    getScheduledMeetings(params: ScheduledMeetingsParams = {}): Observable<ScheduledMeetingsResponse> {
        let httpParams = new HttpParams();
        if (params.mine) httpParams = httpParams.set('mine', 'true');
        if (params.from) httpParams = httpParams.set('from_date', params.from);
        if (params.to)   httpParams = httpParams.set('to_date', params.to);
        return this.http.get<ScheduledMeetingsResponse>(this.base, {
            params: httpParams,
            withCredentials: true,
        });
    }

    saveMeeting(input: MeetingFormInput): Observable<void> {
        const body: Record<string, unknown> = {
            status: 'פגישה',
            meeting_at: input.meeting_at,
            meeting_end_at: input.meeting_end_at ?? null,
            meeting_location_type: input.meeting_location_type,
            meeting_location_text: input.meeting_location_text ?? null,
            meeting_agent_id: input.meeting_agent_id ?? null,
        };
        return this.http.patch<unknown>(
            `${this.leadMgmt}/${input.campaign_id}/leads/${input.lead_id}/status`,
            body,
            { withCredentials: true },
        ).pipe(map(() => void 0));
    }

    createExternalMeeting(input: ExternalMeetingInput): Observable<void> {
        const body: Record<string, unknown> = {
            name: input.name,
            phone_number: input.phone_number,
            meeting_at: input.meeting_at,
            meeting_end_at: input.meeting_end_at ?? null,
            meeting_location_type: input.meeting_location_type,
            meeting_location_text: input.meeting_location_text ?? null,
            meeting_agent_id: input.meeting_agent_id ?? null,
        };
        return this.http.post<unknown>(this.base, body, {
            withCredentials: true,
        }).pipe(map(() => void 0));
    }

    deleteMeeting(input: MeetingDeleteInput): Observable<void> {
        const body: Record<string, unknown> = {
            status: input.replacement_status,
            meeting_at: null,
            meeting_location_type: null,
            meeting_location_text: null,
        };
        return this.http.patch<unknown>(
            `${this.leadMgmt}/${input.campaign_id}/leads/${input.lead_id}/status`,
            body,
            { withCredentials: true },
        ).pipe(map(() => void 0));
    }
}
