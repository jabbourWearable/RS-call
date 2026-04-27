// ── Summary ───────────────────────────────────────────────────────────────────

export interface BillingSummary {
    period_start_utc: string;
    period_end_utc: string;
    org_timezone: string;
    currency: string;

    base_fee_agorot: number;
    call_minutes: number;
    call_cost_agorot: number;
    ai_minutes: number;
    ai_cost_agorot: number;
    extra_numbers_cost_agorot: number;
    total_agorot: number;

    included_number_id: string | null;
}

// ── Line items ────────────────────────────────────────────────────────────────

export interface CallUsageLine {
    call_id: string;
    created_at_utc: string;
    duration_seconds: number;
    billable_minutes: number;
    cost_agorot: number;
    non_billable: boolean;
}

export interface AIUsageLine {
    call_id: string;
    analysis_id: string;
    input_tokens: number | null;
    output_tokens: number | null;
    total_tokens: number;
    ai_minutes: number;
}

export interface PhoneNumberLine {
    org_phone_number_id: string;
    phone_number: string;
    provisioned_at_utc: string;
    included: boolean;
    days_held_in_period: number;
    cost_agorot: number;
}

export type LineItemType = 'calls' | 'ai' | 'numbers';

export interface LineItemsResponse<T> {
    type: LineItemType;
    page: number;
    size: number;
    total: number;
    items: T[];
}

// ── Price list ────────────────────────────────────────────────────────────────

export interface BillingPriceList {
    pricelist_id: string;
    currency: string;
    base_fee_agorot: number;
    per_call_minute_agorot: number;
    ai_fee_agorot: number;
    updated_at: string;
    updated_by: string | null;
}

export interface BillingPriceListUpdate {
    base_fee_agorot?: number;
    per_call_minute_agorot?: number;
    ai_fee_agorot?: number;
}
