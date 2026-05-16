import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { CommonModule } from '@angular/common';
import { TranslateModule } from '@ngx-translate/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

import { CampaignService } from '../../services/campaigns/campaign.service';
import { CampaignOverview } from '../../services/campaigns/campaign.models';
import { CAMPAIGN_STATUS_BADGE, CAMPAIGN_STATUS_I18N } from '../campaigns.component';

/**
 * Single campaign overview page.
 *
 * Renders the full overview for ONE campaign — name, status, settings summary,
 * and full lead + call stats. Backed by the 15-minute Redis cache from feature
 * 021-redis-cache-and-lock; every relevant write (campaign edit, lead create /
 * update / delete, call placed) invalidates the cache immediately so this page
 * always reflects fresh data on its next load.
 *
 * Route: /dashboard/campaigns/:id/overview
 */
@Component({
    selector: 'app-campaign-overview',
    standalone: true,
    imports: [CommonModule, RouterLink, TranslateModule],
    templateUrl: './campaign-overview.component.html',
})
export class CampaignOverviewComponent implements OnInit {

    private readonly campaignService = inject(CampaignService);
    private readonly route = inject(ActivatedRoute);
    // DestroyRef is captured at construction time (an injection context). We
    // pass it explicitly to takeUntilDestroyed() below so the subscription can
    // be wired up inside ngOnInit (which is NOT an injection context).
    private readonly destroyRef = inject(DestroyRef);

    readonly overview = signal<CampaignOverview | null>(null);
    readonly loading = signal<boolean>(true);
    readonly errorKey = signal<string>('');

    readonly statusBadge = CAMPAIGN_STATUS_BADGE;
    readonly statusI18n = CAMPAIGN_STATUS_I18N;

    ngOnInit(): void {
        const campaignId = this.route.snapshot.paramMap.get('id');
        if (!campaignId) {
            this.errorKey.set('CAMPAIGN_OVERVIEW.ERROR_MISSING_ID');
            this.loading.set(false);
            return;
        }

        this.campaignService.getOverview(campaignId)
            .pipe(takeUntilDestroyed(this.destroyRef))
            .subscribe({
                next: (data) => {
                    this.overview.set(data);
                    this.loading.set(false);
                },
                error: () => {
                    this.errorKey.set('CAMPAIGN_OVERVIEW.ERROR_LOAD_FAILED');
                    this.loading.set(false);
                },
            });
    }
}
