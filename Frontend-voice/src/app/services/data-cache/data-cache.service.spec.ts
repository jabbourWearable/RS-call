import { TestBed } from '@angular/core/testing';
import { DataCacheService } from './data-cache.service';

describe('DataCacheService', () => {
    let service: DataCacheService;

    beforeEach(() => {
        TestBed.configureTestingModule({});
        service = TestBed.inject(DataCacheService);
    });

    // ─── peek() ────────────────────────────────────────────────────────────────

    describe('peek()', () => {
        it('returns null when key is absent', () => {
            expect(service.peek('missing', 5000)).toBeNull();
        });

        it('returns { value, fresh:true } immediately after set()', () => {
            service.set('k', 42, 60_000);
            const result = service.peek<number>('k', 5 * 60 * 1000);
            expect(result).toEqual({ value: 42, fresh: true });
        });

        it('returns { value, fresh:false } when storedAt is older than freshMs', () => {
            const pastMs = 10 * 60 * 1000; // 10 min ago
            // set, then backdate storedAt via jasmine clock
            jasmine.clock().install();
            jasmine.clock().mockDate(new Date(Date.now() - pastMs));
            service.set('k', 'old', 60 * 60 * 1000); // expires in 1 h
            jasmine.clock().uninstall();

            const result = service.peek<string>('k', 5 * 60 * 1000); // 5 min fresh window
            expect(result).not.toBeNull();
            expect(result!.value).toBe('old');
            expect(result!.fresh).toBeFalse();
        });

        it('does NOT delete the entry on a fresh:false peek (entry survives)', () => {
            jasmine.clock().install();
            jasmine.clock().mockDate(new Date(Date.now() - 10 * 60 * 1000));
            service.set('k', 'stale', 60 * 60 * 1000);
            jasmine.clock().uninstall();

            service.peek('k', 5 * 60 * 1000); // stale peek
            // key still present after peek
            expect(service.peek('k', 60 * 60 * 1000)?.value).toBe('stale');
        });

        it('returns fresh:true at exactly 1 ms before the freshMs boundary', () => {
            jasmine.clock().install();
            const boundary = 5 * 60 * 1000;
            jasmine.clock().mockDate(new Date(Date.now() - (boundary - 1)));
            service.set('k', true, boundary * 2);
            jasmine.clock().uninstall();

            expect(service.peek<boolean>('k', boundary)?.fresh).toBeTrue();
        });

        it('returns fresh:false at exactly the freshMs boundary', () => {
            jasmine.clock().install();
            const boundary = 5 * 60 * 1000;
            jasmine.clock().mockDate(new Date(Date.now() - boundary));
            service.set('k', true, boundary * 2);
            jasmine.clock().uninstall();

            expect(service.peek<boolean>('k', boundary)?.fresh).toBeFalse();
        });
    });

    // ─── get() / set() — existing behaviour unchanged ──────────────────────────

    describe('get()', () => {
        it('returns null when key is absent', () => {
            expect(service.get('x', 1000)).toBeNull();
        });

        it('returns the value within TTL', () => {
            service.set('x', 'hello', 60_000);
            expect(service.get<string>('x', 60_000)).toBe('hello');
        });

        it('returns null and deletes the entry after TTL expires', () => {
            jasmine.clock().install();
            jasmine.clock().mockDate(new Date(Date.now() - 2000));
            service.set('x', 'bye', 1000); // stored 2s ago, TTL was 1s → already expired
            jasmine.clock().uninstall();

            expect(service.get('x', 1000)).toBeNull();
            // entry was deleted — peek now returns null too
            expect(service.peek('x', 60_000)).toBeNull();
        });
    });

    // ─── clear() ───────────────────────────────────────────────────────────────

    describe('clear()', () => {
        it('removes all entries including ones that would survive peek()', () => {
            service.set('a', 1, 60_000);
            service.set('b', 2, 60_000);
            service.clear();
            expect(service.peek('a', 60_000)).toBeNull();
            expect(service.peek('b', 60_000)).toBeNull();
        });
    });
});
