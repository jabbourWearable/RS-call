// TypeScript contract for the live event stream (feature 020-redis-integration).
// Must mirror Voice-transcript/app/services/realtime_service.py exactly.
// See specs/020-redis-integration/contracts/live-event-payloads.md.

export type LiveCallEventType =
    | 'call.transcription.started'
    | 'call.transcription.completed'
    | 'call.summary.started'
    | 'call.summary.completed'
    | 'inbound.call.notification';

export interface LiveCallEventBase {
    type: LiveCallEventType;
    org_id: string;
    emitted_at: string; // ISO-8601 UTC with millisecond precision
    lead_id?: string | null;
}

export interface CallTranscriptionStarted extends LiveCallEventBase {
    type: 'call.transcription.started';
    call_id: string;
}

export interface CallTranscriptionCompleted extends LiveCallEventBase {
    type: 'call.transcription.completed';
    call_id: string;
}

export interface CallSummaryStarted extends LiveCallEventBase {
    type: 'call.summary.started';
    call_id: string;
}

export interface CallSummaryCompleted extends LiveCallEventBase {
    type: 'call.summary.completed';
    call_id: string;
    summary_status: 'available' | 'empty' | 'failed' | 'skipped';
}

export interface InboundCallNotificationEvent extends LiveCallEventBase {
    type: 'inbound.call.notification';
    notification_id: string;
    call_id: string | null;
    unknown_id: string | null;
}

export type LiveCallEvent =
    | CallTranscriptionStarted
    | CallTranscriptionCompleted
    | CallSummaryStarted
    | CallSummaryCompleted
    | InboundCallNotificationEvent;
