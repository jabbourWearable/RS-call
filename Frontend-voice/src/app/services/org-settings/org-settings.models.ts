/** Subscription plan tiers (feature 032-subscription-plan-tiers). */
export type PlanTier = 'free' | 'pro';

export interface OrgSettings {
    org_id: string;
    org_name: string;
    plan: PlanTier;
    bus_type: string | null;
    max_phone_numbers: number;
    num_agents: number;
    /** IANA timezone identifier, e.g. "Asia/Jerusalem", "UTC". */
    timezone: string;
    /** True until an admin explicitly saves the timezone field via PATCH. */
    timezone_is_default: boolean;
    /** Free-plan trial allowance in minutes (capped at 50). null for paid plans. */
    free_call_minutes_allowance?: number | null;
    /** Billable minutes used in the current Free period. null for paid plans. */
    free_minutes_used?: number | null;
    /** Minutes remaining in the Free trial. null for paid plans. */
    free_minutes_remaining?: number | null;
}

export interface OrgSettingsUpdate {
    org_name?: string;
    bus_type?: string | null;
    max_phone_numbers?: number;
    /**
     * Sending this field flips `timezone_is_default` to false server-side,
     * even when the value equals the current default.
     */
    timezone?: string;
}

// ─── Org-level default AI prompts (owner-only, feature 035) ──────────────────
// Served by a separate owner-gated endpoint; a campaign override still wins
// over these, and clearing one (revert flag) falls back to the system default.

export interface OrgPrompts {
    summary_prompt_default: string | null;
    briefing_prompt_default: string | null;
}

export interface SaveOrgPromptsRequest {
    summary_prompt_default?: string | null;
    revert_summary_prompt?: boolean;
    briefing_prompt_default?: string | null;
    revert_briefing_prompt?: boolean;
}
