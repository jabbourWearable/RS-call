export interface OrgSettings {
    org_id: string;
    org_name: string;
    plan: string;
    bus_type: string | null;
    max_phone_numbers: number;
    num_agents: number;
    /** IANA timezone identifier, e.g. "Asia/Jerusalem", "UTC". */
    timezone: string;
    /** True until an admin explicitly saves the timezone field via PATCH. */
    timezone_is_default: boolean;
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
