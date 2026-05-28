import { Component, DestroyRef, OnInit, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { of } from 'rxjs';
import { WelcomeComponent } from './welcome/welcome.component';
import { StatsComponent } from './stats/stats.component';
import { TotalLeadsByCampaign } from './total-leads-in-campaign/total-leads-in-campaign.component';
import { RecentClientsComponent } from './recent-clients/recent-clients.component';
import { DashboardService } from '../../services/dashboard/dashboard.service';
import { DashboardOverview, FollowUpToday, CampaignSummary } from '../../services/dashboard/dashboard.models';
import { LoadingShellComponent } from '../../common/loading/loading-shell.component';
import { LoadingStateService } from '../../common/loading/loading-state.service';
import { DataCacheService } from '../../services/data-cache/data-cache.service';

@Component({
    selector: 'app-real-estate-agent',
    imports: [WelcomeComponent, StatsComponent, TotalLeadsByCampaign, RecentClientsComponent, LoadingShellComponent],
    templateUrl: './real-estate-agent.component.html',
    styleUrl: './real-estate-agent.component.scss'
})
export class RealEstateAgentComponent implements OnInit {

    private static readonly CACHE_KEY = 'dashboard:overview';
    private static readonly CACHE_TTL_MS = 5 * 60 * 1000;

    readonly routeKey = '/dashboard';

    totalLeads = 0;
    totalContacts = 0;
    closedDeals = 0;
    followUps: FollowUpToday[] = [];
    campaigns: CampaignSummary[] = [];

    private readonly loadingState = inject(LoadingStateService);
    private readonly dataCache = inject(DataCacheService);
    private readonly destroyRef = inject(DestroyRef);

    constructor(private dashboardService: DashboardService) {}

    ngOnInit(): void {
        const cached = this.dataCache.peek<DashboardOverview>(
            RealEstateAgentComponent.CACHE_KEY,
            RealEstateAgentComponent.CACHE_TTL_MS,
        );

        if (cached) {
            this.apply(cached.value);
            this.loadingState.startCritical(this.routeKey, of(cached.value)).subscribe();
            if (!cached.fresh) {
                this.revalidate();
            }
            return;
        }

        this.loadingState
            .startCritical(this.routeKey, this.dashboardService.getOverview())
            .pipe(takeUntilDestroyed(this.destroyRef))
            .subscribe({
                next: (data) => this.store(data),
                error: (err) => console.error('Failed to load dashboard overview', err),
            });
    }

    private revalidate(): void {
        this.loadingState
            .startOptional(this.routeKey, this.dashboardService.getOverview())
            .pipe(takeUntilDestroyed(this.destroyRef))
            .subscribe({
                next: (data) => this.store(data),
                error: () => { /* keep stale data — silent */ },
            });
    }

    private store(data: DashboardOverview): void {
        this.apply(data);
        this.dataCache.set(
            RealEstateAgentComponent.CACHE_KEY,
            data,
            RealEstateAgentComponent.CACHE_TTL_MS,
        );
    }

    private apply(data: DashboardOverview): void {
        this.totalLeads = data.total_leads;
        this.totalContacts = data.total_contacts;
        this.closedDeals = data.closed_deals;
        this.followUps = data.follow_ups_today;
        this.campaigns = data.campaigns;
    }

}
