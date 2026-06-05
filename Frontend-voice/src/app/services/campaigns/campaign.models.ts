import { AiSection } from '../../common/ai-sections/ai-sections.component';

// ─── Campaign Status ──────────────────────────────────────────────────────────

export type CampaignStatus = 'draft' | 'active' | 'paused' | 'completed';

export type CallingAlgorithm = 'priority' | 'random' | 'sequential';

// ─── Campaign Settings ────────────────────────────────────────────────────────

export interface CampaignStatusConfig {
    statuses: string[];
}

export interface CampaignSettings {
    settings_id: string;
    campaign_id: string;
    primary_phone_id: string | null;
    secondary_phone_id: string | null;
    primary_phone_number: string | null;
    secondary_phone_number: string | null;
    change_number_after: number | null;
    max_calls_to_unanswered_lead: number;
    calling_algorithm: CallingAlgorithm;
    cooldown_minutes: number;
    ring_timeout_seconds: number;
    campaign_status: CampaignStatusConfig;
    summary_prompt_override?: string | null;
    briefing_prompt_override?: string | null;
    created_at: string;
    updated_at: string;
}

// ─── Campaign ─────────────────────────────────────────────────────────────────

export interface Campaign {
    campaign_id: string;
    org_id: string;
    created_by: string;
    name: string;
    description: string | null;
    status: CampaignStatus;
    created_at: string;
    updated_at: string;
    settings: CampaignSettings;
}

// ─── Campaign Stats (from /lead_management/{id}/stats) ───────────────────────

export interface CampaignStats {
    total_leads: number;
    pending: number;
    answered: number;
    closed_deals: number;
    not_relevant: number;
    follow_up: number;
    do_not_call: number;
    calls_today: number;
    total_calls_performed: number;
}

// ─── Campaign Overview Stats (from /campaigns/all-overviews) ─────────────────

export interface CampaignOverviewStats {
    total_leads: number;
    pending: number;
    answered: number;
    not_relevant: number;
    closed_deals: number;
    follow_up: number;
    do_not_call: number;
    total_calls: number;
    answered_calls: number;
    calls_today: number;
}

// ─── Campaign Overview (from /campaigns/all-overviews) ───────────────────────

export interface CampaignOverview {
    campaign_id: string;
    name: string;
    description: string | null;
    status: CampaignStatus;
    created_at: string;
    updated_at: string;
    settings: CampaignSettings;
    stats: CampaignOverviewStats;
}

// ─── Requests ────────────────────────────────────────────────────────────────

export interface CreateCampaignRequest {
    name: string;
    description?: string;
}

export interface UpdateCampaignRequest {
    name?: string;
    description?: string;
    status?: CampaignStatus;
}

export interface UpdateCampaignSettingsRequest {
    primary_phone_id?: string | null;
    secondary_phone_id?: string | null;
    change_number_after?: number | null;
    max_calls_to_unanswered_lead?: number;
    calling_algorithm?: CallingAlgorithm;
    cooldown_minutes?: number;
    ring_timeout_seconds?: number;
    campaign_status?: CampaignStatusConfig;
}

// AI prompt overrides are owner-only and travel through a separate endpoint
// (PATCH /campaigns/{id}/settings/prompts) — feature 035-campaign-prompt-studio.
// Mirrors the backend CampaignPromptsUpdateRequest. Revert wins over override.
export interface SavePromptsRequest {
    summary_prompt_override?: string | null;
    revert_summary_prompt?: boolean;
    briefing_prompt_override?: string | null;
    revert_briefing_prompt?: boolean;
}

// ─── Inline prompt testing studio (feature 035 US3) ──────────────────────────
// Mirrors the backend PromptTest models on POST /campaigns/prompt-test.

export type PromptType = 'summary' | 'briefing';

export interface PromptTestRequest {
    prompt_type: PromptType;
    prompt_text: string;
    sample_input: string;
    campaign_id?: string;
}

export interface PromptTestResponse {
    prompt_type: PromptType;
    status: 'success' | 'error';
    // Generic sections envelope (customizable output, feature 035). Present when
    // a summary prompt emits the new shape; the studio renders it generically.
    sections?: AiSection[] | null;
    summary_sections?: { [key: string]: unknown } | null;   // legacy 6-key shape
    output_text?: string | null;
    input_tokens?: number | null;
    output_tokens?: number | null;
    error?: string | null;
}
