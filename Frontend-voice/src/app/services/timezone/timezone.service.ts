import { Injectable, inject } from '@angular/core';

import { AuthService } from '../auth/auth.service';

/** Curated picker list — must mirror backend `timezone_service.CURATED_ZONES`. */
export const CURATED_ZONES = [
    'Asia/Jerusalem',
    'UTC',
    'Europe/London',
    'Europe/Berlin',
    'America/New_York',
    'America/Los_Angeles',
] as const;

export const FALLBACK_ZONE = 'UTC';

@Injectable({ providedIn: 'root' })
export class TimezoneService {
    private readonly auth = inject(AuthService);

    readonly curatedZones: readonly string[] = CURATED_ZONES;

    /** All IANA zones the runtime knows about (~600 entries). */
    getAllZones(): string[] {
        // `Intl.supportedValuesOf` is supported in every evergreen browser.
        const supported = (Intl as any).supportedValuesOf;
        if (typeof supported !== 'function') {
            return [...CURATED_ZONES];
        }
        return supported('timeZone') as string[];
    }

    /** Case-insensitive substring match on the full IANA list. */
    searchZones(query: string): string[] {
        const q = (query ?? '').trim().toLowerCase();
        if (!q) {
            return [...CURATED_ZONES];
        }
        return this.getAllZones().filter((z) => z.toLowerCase().includes(q));
    }

    /** True iff `value` is a recognised IANA zone in this runtime. */
    isValidZone(value: string | null | undefined): boolean {
        if (!value) return false;
        try {
            // Attempt to construct a formatter — throws RangeError on bad zone.
            new Intl.DateTimeFormat('en-US', { timeZone: value });
            return true;
        } catch {
            return false;
        }
    }

    /** Resolve the active org timezone from AuthService, or UTC if missing. */
    getOrgTimezone(): string {
        const tz = this.auth.getOrgTimezone();
        return this.isValidZone(tz) ? tz : FALLBACK_ZONE;
    }

    /** Localised UTC-offset suffix (e.g. "UTC+3", "UTC-5") computed live. */
    offsetLabel(zone: string, at: Date = new Date()): string {
        if (!this.isValidZone(zone)) {
            return 'UTC';
        }
        const fmt = new Intl.DateTimeFormat('en-US', {
            timeZone: zone,
            timeZoneName: 'shortOffset',
        });
        const part = fmt.formatToParts(at).find((p) => p.type === 'timeZoneName');
        // shortOffset returns e.g. "GMT+3"; normalise to "UTC+3".
        return (part?.value ?? 'UTC').replace(/^GMT/, 'UTC');
    }

    /** Format a value in the org timezone using `Intl.DateTimeFormat`.
     *
     *  Naive ISO strings (no `Z`, no `±HH:MM` suffix) are treated as UTC —
     *  the backend stores `datetime.utcnow()` and serialises without a
     *  timezone marker, so JS would otherwise misread them as browser-local
     *  time and shift the instant by the local offset. */
    format(
        value: Date | string | number | null | undefined,
        zone: string,
        opts: Intl.DateTimeFormatOptions = { dateStyle: 'short', timeStyle: 'short' },
        locale: string = 'he-IL',
    ): string {
        if (value == null || value === '') return '';
        const d = this.toDate(value);
        if (!d || isNaN(d.getTime())) return '';
        return new Intl.DateTimeFormat(locale, { ...opts, timeZone: zone }).format(d);
    }

    /** Parse a value into a `Date`. Naive ISO strings are anchored to UTC. */
    private toDate(value: Date | string | number): Date | null {
        if (value instanceof Date) return value;
        if (typeof value === 'number') return new Date(value);
        if (typeof value === 'string') {
            // ISO 8601 without timezone marker → assume UTC (backend convention).
            const isIsoNaive =
                /^\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}/.test(value) &&
                !/[zZ]|[+\-]\d{2}:?\d{2}$/.test(value);
            return isIsoNaive ? new Date(value + 'Z') : new Date(value);
        }
        return null;
    }

    /** Year/month/day/hour/minute as numbers in the org timezone — used by
     *  callers that need to bucket events into "today/yesterday" or compute
     *  day-headers. Avoids re-implementing zone math by going through Intl. */
    partsInZone(value: Date, zone: string): {
        year: number;
        month: number;
        day: number;
        hour: number;
        minute: number;
    } {
        const fmt = new Intl.DateTimeFormat('en-CA', {
            timeZone: zone,
            year: 'numeric',
            month: '2-digit',
            day: '2-digit',
            hour: '2-digit',
            minute: '2-digit',
            hourCycle: 'h23',
        });
        const parts: Record<string, string> = {};
        for (const p of fmt.formatToParts(value)) {
            if (p.type !== 'literal') parts[p.type] = p.value;
        }
        return {
            year: Number(parts['year']),
            month: Number(parts['month']),
            day: Number(parts['day']),
            hour: Number(parts['hour']),
            minute: Number(parts['minute']),
        };
    }

    /** Convert a wall-clock value picked in the org timezone (e.g. from a
     *  date+time picker) into an absolute UTC ISO instant for submission.
     *  Handles DST transitions deterministically by reconciling the chosen
     *  wall-clock value against the resulting offset. */
    wallClockToUtc(wallClock: string | { y: number; mo: number; d: number; h: number; mi: number }, zone: string): string {
        const w = typeof wallClock === 'string' ? this.parseWallClock(wallClock) : wallClock;
        // First approximation: treat the parts as if they were UTC.
        let guess = Date.UTC(w.y, w.mo - 1, w.d, w.h, w.mi, 0);
        // Find the offset that the zone applies to that approximate instant
        // and shift back. One iteration is enough for non-pathological zones;
        // DST boundaries near the chosen wall-clock are corrected on the
        // second pass.
        for (let i = 0; i < 2; i++) {
            const parts = this.partsInZone(new Date(guess), zone);
            const wallAsUtc = Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, 0);
            const drift = wallAsUtc - guess;
            if (drift === 0) break;
            guess -= drift;
        }
        return new Date(guess).toISOString();
    }

    private parseWallClock(s: string): { y: number; mo: number; d: number; h: number; mi: number } {
        // Accepts ISO-ish "YYYY-MM-DDTHH:MM" or "YYYY-MM-DD HH:MM".
        const m = s.match(/^(\d{4})-(\d{2})-(\d{2})[T\s](\d{2}):(\d{2})/);
        if (!m) throw new Error(`Unparseable wall-clock string: ${s}`);
        return {
            y: Number(m[1]),
            mo: Number(m[2]),
            d: Number(m[3]),
            h: Number(m[4]),
            mi: Number(m[5]),
        };
    }
}
