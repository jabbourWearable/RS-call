import { Pipe, PipeTransform, inject } from '@angular/core';

import { AuthService } from '../auth/auth.service';
import { TimezoneService } from './timezone.service';

export type OrgDateFormat = 'date' | 'time' | 'datetime' | Intl.DateTimeFormatOptions;

const PRESETS: Record<'date' | 'time' | 'datetime', Intl.DateTimeFormatOptions> = {
    date: { year: 'numeric', month: '2-digit', day: '2-digit' },
    time: { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' },
    datetime: {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23',
    },
};

/** Format a date in the active organisation's timezone.
 *
 *  Pure: false because the active org timezone can change at runtime
 *  (admin updates General Settings → AuthService refreshes currentUser);
 *  re-running on every change-detection tick keeps every screen in sync. */
@Pipe({ standalone: true, name: 'orgDate', pure: false })
export class OrgDatePipe implements PipeTransform {
    private readonly tz = inject(TimezoneService);
    private readonly auth = inject(AuthService);

    transform(
        value: Date | string | number | null | undefined,
        format: OrgDateFormat = 'datetime',
        locale: string = 'he-IL',
    ): string {
        const opts = typeof format === 'string' ? PRESETS[format] : format;
        const zone = this.auth.getOrgTimezone();
        return this.tz.format(value, zone, opts, locale);
    }
}
