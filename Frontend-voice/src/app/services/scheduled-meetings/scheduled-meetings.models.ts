import { LeadStatusValue } from '../leads/lead.models';

export type MeetingLocationType = 'online' | 'location' | 'none';

export interface MeetingEvent {
    lead_id: string;
    campaign_id: string;
    campaign_name: string | null;
    name: string | null;
    phone_number: string | null;
    meeting_at: string;           // ISO-8601 UTC
    meeting_end_at: string | null; // ISO-8601 UTC, optional end time
    meeting_location_type: MeetingLocationType;
    meeting_location_text: string | null;
    scheduled_by: string | null;
    scheduled_by_name: string | null;
    is_external: boolean;
}

export interface ScheduledMeetingsResponse {
    meetings: MeetingEvent[];
    total: number;
    truncated: boolean;
}

export interface ScheduledMeetingsParams {
    mine?: boolean;
    from?: string;   // YYYY-MM-DD
    to?: string;     // YYYY-MM-DD
}

export interface MeetingFormInput {
    lead_id: string;
    campaign_id: string;
    meeting_at: string;                    // ISO-8601 datetime string
    meeting_end_at?: string | null;        // optional end time
    meeting_location_type: MeetingLocationType;
    meeting_location_text: string | null;
    meeting_agent_id?: string | null;      // responsible agent (reuses meeting_scheduled_by)
}

export interface ExternalMeetingInput {
    name: string;
    phone_number: string;
    meeting_at: string;                    // ISO-8601 datetime string
    meeting_end_at?: string | null;        // optional end time
    meeting_location_type: MeetingLocationType;
    meeting_location_text: string | null;
    meeting_agent_id?: string | null;      // responsible agent (reuses meeting_scheduled_by)
}

export interface MeetingDeleteInput {
    lead_id: string;
    campaign_id: string;
    replacement_status: LeadStatusValue;
}

export const MEETING_COLORS: Record<MeetingLocationType, string> = {
    online:   '#3b82f6',   // blue-500  — virtual/digital
    location: '#10b981',   // emerald-500 — physical presence
    none:     '#64748b',   // slate-500  — unspecified
};

// Note: 'פולו אפ' is intentionally excluded — it requires a follow_up_date the
// cancel flow does not collect, so the status PATCH would 400. See feature 034.
export const REPLACEMENT_STATUSES: LeadStatusValue[] = [
    'ממתין', 'ענה', 'לא רלוונטי', 'עסקה נסגרה', 'אל תתקשר',
];
