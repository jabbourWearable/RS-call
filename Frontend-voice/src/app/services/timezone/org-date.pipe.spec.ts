import { TestBed } from '@angular/core/testing';

import { AuthService } from '../auth/auth.service';
import { OrgDatePipe } from './org-date.pipe';
import { TimezoneService } from './timezone.service';

class AuthStub {
    private zone = 'Asia/Jerusalem';
    setOrgTimezone(z: string) {
        this.zone = z;
    }
    getOrgTimezone() {
        return this.zone;
    }
}

describe('OrgDatePipe', () => {
    let pipe: OrgDatePipe;
    let auth: AuthStub;

    beforeEach(() => {
        auth = new AuthStub();
        TestBed.configureTestingModule({
            providers: [
                TimezoneService,
                OrgDatePipe,
                { provide: AuthService, useValue: auth },
            ],
        });
        pipe = TestBed.inject(OrgDatePipe);
    });

    it('returns empty string for nullish input', () => {
        expect(pipe.transform(null)).toBe('');
        expect(pipe.transform(undefined)).toBe('');
        expect(pipe.transform('')).toBe('');
    });

    it('formats a UTC ISO instant in the org timezone', () => {
        const iso = '2026-07-01T09:00:00Z';
        auth.setOrgTimezone('Asia/Jerusalem');
        const israel = pipe.transform(iso, 'time', 'en-US');
        auth.setOrgTimezone('UTC');
        const utc = pipe.transform(iso, 'time', 'en-US');
        expect(israel).not.toBe(utc);
        expect(israel).toContain('12');
        expect(utc).toContain('09');
    });

    it('falls back gracefully when no user is loaded', () => {
        auth.setOrgTimezone(null as any);
        const result = pipe.transform('2026-07-01T09:00:00Z', 'date', 'en-US');
        expect(result).not.toBe('');
    });
});
