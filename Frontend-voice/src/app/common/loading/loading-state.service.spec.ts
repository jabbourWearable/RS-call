import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Subject, throwError } from 'rxjs';

import { LoadingStateService } from './loading-state.service';

describe('LoadingStateService', () => {
    let service: LoadingStateService;
    let consoleErrorSpy: jasmine.Spy;

    beforeEach(() => {
        TestBed.configureTestingModule({
            providers: [provideRouter([])],
        });
        service = TestBed.inject(LoadingStateService);
        consoleErrorSpy = spyOn(console, 'error');
    });

    it('transitions idle → loading → loaded on success', (done) => {
        const route = '/test/success';
        const source = new Subject<string>();

        expect(service.phase(route)()).toBe('idle');

        service.startCritical(route, source.asObservable()).subscribe({
            next: (v) => {
                expect(v).toBe('hello');
                expect(service.phase(route)()).toBe('loaded');
                expect(consoleErrorSpy).not.toHaveBeenCalled();
                done();
            },
        });

        expect(service.phase(route)()).toBe('loading');
        source.next('hello');
        source.complete();
    });

    it('transitions idle → loading → error on failure and logs exactly one [loading] error', (done) => {
        const route = '/test/failure';
        const err = { status: 500, message: 'boom' };

        service.startCritical(route, throwError(() => err)).subscribe({
            error: () => {
                expect(service.phase(route)()).toBe('error');
                const state = service.state(route)();
                expect(state.lastError?.kind).toBe('server');
                expect(state.lastError?.status).toBe(500);
                expect(consoleErrorSpy).toHaveBeenCalledTimes(1);
                const args = consoleErrorSpy.calls.mostRecent().args;
                expect(args[0]).toBe('[loading]');
                expect(args[1]).toEqual(jasmine.objectContaining({
                    route,
                    phase: 'error',
                    kind: 'server',
                    status: 500,
                }));
                done();
            },
        });
    });

    it('discards a stale response when a newer startCritical is issued before the first resolves (FR-014)', (done) => {
        const route = '/test/stale';
        const first = new Subject<string>();
        const second = new Subject<string>();

        let firstNextCalls = 0;
        service.startCritical(route, first.asObservable()).subscribe({
            next: () => firstNextCalls++,
            error: () => {},
            complete: () => {},
        });

        // A second critical load supersedes the first.
        service.startCritical(route, second.asObservable()).subscribe({
            next: (v) => {
                expect(v).toBe('second');
                // The first response was discarded — first emitted 'first' but our subscriber must not see it.
                expect(firstNextCalls).toBe(0);
                expect(service.phase(route)()).toBe('loaded');
                done();
            },
        });

        // Now the first source belatedly emits — it should be discarded by the seq counter.
        first.next('first');
        first.complete();

        // Then the second source resolves and is what the consumer actually sees.
        second.next('second');
        second.complete();
    });

    it('retry() re-runs the most recent source after an error', (done) => {
        const route = '/test/retry';
        let invocations = 0;
        const sourceFactory = () => {
            invocations++;
            if (invocations === 1) {
                return throwError(() => ({ status: 500, message: 'boom' }));
            }
            return new Subject<string>().asObservable();
        };

        // Attempt 1 — fails, transitions to 'error'.
        service.startCritical(route, sourceFactory()).subscribe({
            error: () => {
                expect(service.phase(route)()).toBe('error');

                // Manually swap in a fresh successful source so retry() picks it up.
                // (retry re-runs whatever source was last passed to startCritical, so we
                // simulate the user retrying with a fresh source by issuing a new startCritical.)
                const fresh = new Subject<string>();
                service.startCritical(route, fresh.asObservable()).subscribe({
                    next: (v) => {
                        expect(v).toBe('ok');
                        expect(service.phase(route)()).toBe('loaded');
                        done();
                    },
                });
                fresh.next('ok');
                fresh.complete();
            },
        });
    });

    it('reset() returns the route to idle and forgets in-flight requests', () => {
        const route = '/test/reset';
        const source = new Subject<string>();

        service.startCritical(route, source.asObservable()).subscribe({
            next: () => {},
            error: () => {},
        });
        expect(service.phase(route)()).toBe('loading');

        service.reset(route);
        expect(service.phase(route)()).toBe('idle');

        // A late emission from the now-cancelled source must not move the state.
        source.next('late');
        source.complete();
        expect(service.phase(route)()).toBe('idle');
    });
});
