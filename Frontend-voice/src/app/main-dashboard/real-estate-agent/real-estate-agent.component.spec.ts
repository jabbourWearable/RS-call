import { ComponentFixture, TestBed, fakeAsync, tick } from '@angular/core/testing';
import { Subject, of, throwError } from 'rxjs';
import { provideRouter } from '@angular/router';

import { RealEstateAgentComponent } from './real-estate-agent.component';
import { DashboardService } from '../../services/dashboard/dashboard.service';
import { DataCacheService } from '../../services/data-cache/data-cache.service';
import { LoadingStateService } from '../../common/loading/loading-state.service';
import { DashboardOverview } from '../../services/dashboard/dashboard.models';

const MOCK_OVERVIEW: DashboardOverview = {
    total_leads: 10,
    total_contacts: 5,
    closed_deals: 2,
    total_calls: 100,
    total_calls_today: 8,
    follow_ups_today: [],
    campaigns: [],
};

const UPDATED_OVERVIEW: DashboardOverview = {
    ...MOCK_OVERVIEW,
    total_leads: 99,
    total_contacts: 88,
    closed_deals: 7,
};

describe('RealEstateAgentComponent', () => {
    let fixture: ComponentFixture<RealEstateAgentComponent>;
    let component: RealEstateAgentComponent;
    let dashboardSpy: jasmine.SpyObj<DashboardService>;
    let dataCache: DataCacheService;
    let loadingState: LoadingStateService;

    beforeEach(async () => {
        dashboardSpy = jasmine.createSpyObj('DashboardService', ['getOverview']);

        await TestBed.configureTestingModule({
            imports: [RealEstateAgentComponent],
            providers: [
                provideRouter([]),
                { provide: DashboardService, useValue: dashboardSpy },
            ],
        })
        .overrideComponent(RealEstateAgentComponent, {
            // Strip child component imports so their own dependencies are not needed.
            set: { template: '<div></div>', imports: [] },
        })
        .compileComponents();

        dataCache = TestBed.inject(DataCacheService);
        loadingState = TestBed.inject(LoadingStateService);
        fixture = TestBed.createComponent(RealEstateAgentComponent);
        component = fixture.componentInstance;
    });

    afterEach(() => {
        dataCache.clear();
        fixture.destroy();
    });

    // ─── US1: Instant return within 5 minutes (fresh cache) ────────────────────

    describe('US1 — fresh cache path', () => {
        beforeEach(() => {
            // Seed a fresh entry (stored just now — within the 5-min window)
            dataCache.set('dashboard:overview', MOCK_OVERVIEW, 5 * 60 * 1000);
        });

        it('makes zero calls to DashboardService.getOverview', () => {
            fixture.detectChanges(); // triggers ngOnInit
            expect(dashboardSpy.getOverview).not.toHaveBeenCalled();
        });

        it('populates component fields from the cached value', () => {
            fixture.detectChanges();
            expect(component.totalLeads).toBe(10);
            expect(component.totalContacts).toBe(5);
            expect(component.closedDeals).toBe(2);
        });

        it('reaches loaded phase synchronously — no visible loading state', () => {
            fixture.detectChanges();
            expect(loadingState.phase('/dashboard')()).toBe('loaded');
        });
    });

    // ─── US2: Silent background refresh after 5 minutes (stale cache) ──────────

    describe('US2 — stale cache path', () => {
        beforeEach(() => {
            // Backdate storedAt to simulate data that is > 5 min old
            jasmine.clock().install();
            jasmine.clock().mockDate(new Date(Date.now() - 6 * 60 * 1000));
            dataCache.set('dashboard:overview', MOCK_OVERVIEW, 60 * 60 * 1000);
            jasmine.clock().uninstall();
        });

        it('renders stale data immediately with no spinner', () => {
            dashboardSpy.getOverview.and.returnValue(new Subject<DashboardOverview>().asObservable());
            fixture.detectChanges();

            expect(component.totalLeads).toBe(10);
            expect(loadingState.phase('/dashboard')()).toBe('loaded');
        });

        it('fires exactly one background getOverview request', () => {
            dashboardSpy.getOverview.and.returnValue(new Subject<DashboardOverview>().asObservable());
            fixture.detectChanges();

            expect(dashboardSpy.getOverview).toHaveBeenCalledTimes(1);
        });

        it('updates fields in place when the background refresh succeeds', () => {
            dashboardSpy.getOverview.and.returnValue(of(UPDATED_OVERVIEW));
            fixture.detectChanges();

            expect(component.totalLeads).toBe(99);
            expect(component.totalContacts).toBe(88);
        });

        it('resets cache freshness after a successful background refresh', () => {
            dashboardSpy.getOverview.and.returnValue(of(UPDATED_OVERVIEW));
            fixture.detectChanges();

            const cached = dataCache.peek<DashboardOverview>('dashboard:overview', 5 * 60 * 1000);
            expect(cached?.fresh).toBeTrue();
            expect(cached?.value.total_leads).toBe(99);
        });

        it('keeps stale fields and triggers no error UI when background refresh fails', () => {
            dashboardSpy.getOverview.and.returnValue(throwError(() => new Error('network error')));
            fixture.detectChanges();

            expect(component.totalLeads).toBe(10); // stale value retained
            expect(loadingState.phase('/dashboard')()).toBe('loaded'); // no error phase
        });
    });

    // ─── US3: First visit / cold load ──────────────────────────────────────────

    describe('US3 — cold load path', () => {
        it('calls DashboardService.getOverview once when cache is empty', fakeAsync(() => {
            const source$ = new Subject<DashboardOverview>();
            dashboardSpy.getOverview.and.returnValue(source$.asObservable());

            fixture.detectChanges(); // ngOnInit → startCritical(getOverview())
            expect(dashboardSpy.getOverview).toHaveBeenCalledTimes(1);
            tick(35_000); // past timeout so timers don't leak
        }));

        it('populates fields and writes cache after the response arrives', fakeAsync(() => {
            const source$ = new Subject<DashboardOverview>();
            dashboardSpy.getOverview.and.returnValue(source$.asObservable());

            fixture.detectChanges();
            source$.next(MOCK_OVERVIEW);
            source$.complete();

            expect(component.totalLeads).toBe(10);
            expect(component.totalContacts).toBe(5);

            const cached = dataCache.peek<DashboardOverview>('dashboard:overview', 5 * 60 * 1000);
            expect(cached).not.toBeNull();
            expect(cached!.fresh).toBeTrue();
            tick(35_000);
        }));

        it('enters the loading phase on cold start (no early loaded state)', fakeAsync(() => {
            // source never emits — loading phase persists
            dashboardSpy.getOverview.and.returnValue(new Subject<DashboardOverview>().asObservable());

            fixture.detectChanges();
            expect(loadingState.phase('/dashboard')()).toBe('loading');
            tick(35_000); // past timeout so no timer leaks
        }));

        it('starts cold after dataCache.clear() (simulates post-logout fresh session)', fakeAsync(() => {
            // First load populates cache
            dashboardSpy.getOverview.and.returnValue(of(MOCK_OVERVIEW));
            fixture.detectChanges();
            expect(dataCache.peek('dashboard:overview', 5 * 60 * 1000)).not.toBeNull();

            // Simulate logout
            dataCache.clear();
            expect(dataCache.peek('dashboard:overview', 5 * 60 * 1000)).toBeNull();

            // A fresh component should do a cold load
            fixture.destroy();
            const newFixture = TestBed.createComponent(RealEstateAgentComponent);
            const source$ = new Subject<DashboardOverview>();
            dashboardSpy.getOverview.and.returnValue(source$.asObservable());
            newFixture.detectChanges();

            expect(dashboardSpy.getOverview).toHaveBeenCalledTimes(2); // original + new cold load
            newFixture.destroy();
            tick(35_000);
        }));
    });
});
