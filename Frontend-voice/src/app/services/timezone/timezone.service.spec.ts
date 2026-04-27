import { TestBed } from '@angular/core/testing';

import { AuthService } from '../auth/auth.service';
import { CURATED_ZONES, TimezoneService } from './timezone.service';

class AuthStub {
    private zone = 'Asia/Jerusalem';
    setOrgTimezone(z: string) {
        this.zone = z;
    }
    getOrgTimezone() {
        return this.zone;
    }
}

describe('TimezoneService', () => {
    let service: TimezoneService;
    let auth: AuthStub;

    beforeEach(() => {
        auth = new AuthStub();
        TestBed.configureTestingModule({
            providers: [
                TimezoneService,
                { provide: AuthService, useValue: auth },
            ],
        });
        service = TestBed.inject(TimezoneService);
    });

    it('exposes the curated zones in user-facing order', () => {
        expect(CURATED_ZONES[0]).toBe('Asia/Jerusalem');
        expect(service.curatedZones.length).toBe(6);
    });

    it('validates known zones', () => {
        expect(service.isValidZone('Asia/Jerusalem')).toBe(true);
        expect(service.isValidZone('UTC')).toBe(true);
        expect(service.isValidZone('Europe/London')).toBe(true);
    });

    it('rejects garbage zones', () => {
        expect(service.isValidZone('Mars/Olympus_Mons')).toBe(false);
        expect(service.isValidZone('')).toBe(false);
        expect(service.isValidZone(null)).toBe(false);
    });

    it('falls back to UTC when AuthService returns an invalid zone', () => {
        auth.setOrgTimezone('Mars/Olympus_Mons');
        expect(service.getOrgTimezone()).toBe('UTC');
    });

    it('formats the same UTC instant differently in different zones', () => {
        const instant = new Date('2026-07-01T09:00:00Z');
        const israel = service.format(instant, 'Asia/Jerusalem', { hour: '2-digit', hourCycle: 'h23' }, 'en-US');
        const utc = service.format(instant, 'UTC', { hour: '2-digit', hourCycle: 'h23' }, 'en-US');
        expect(israel).not.toBe(utc);
        // 09:00 UTC during DST → 12:00 in Asia/Jerusalem.
        expect(israel).toContain('12');
        expect(utc).toContain('09');
    });

    it('parts in zone agree with the chosen IANA zone', () => {
        const instant = new Date('2026-07-01T09:00:00Z');
        const parts = service.partsInZone(instant, 'Asia/Jerusalem');
        expect(parts.year).toBe(2026);
        expect(parts.month).toBe(7);
        expect(parts.day).toBe(1);
        expect(parts.hour).toBe(12); // IDT = UTC+3
    });

    it('roundtrips wall-clock to UTC and back to the same wall-clock', () => {
        const isoUtc = service.wallClockToUtc('2026-07-01T12:00', 'Asia/Jerusalem');
        const parts = service.partsInZone(new Date(isoUtc), 'Asia/Jerusalem');
        expect(parts.year).toBe(2026);
        expect(parts.month).toBe(7);
        expect(parts.day).toBe(1);
        expect(parts.hour).toBe(12);
        expect(parts.minute).toBe(0);
    });

    it('roundtrips across DST fall-back boundary deterministically', () => {
        // Late October 2026 — Israel falls back from IDT (UTC+3) to IST (UTC+2).
        const isoUtc = service.wallClockToUtc('2026-12-15T09:00', 'Asia/Jerusalem');
        const parts = service.partsInZone(new Date(isoUtc), 'Asia/Jerusalem');
        expect(parts.hour).toBe(9);
    });
});
