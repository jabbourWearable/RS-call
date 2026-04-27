import { Component, inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule } from '@ngx-translate/core';

import { BillingService } from '../../services/billing/billing.service';
import { BillingPriceList } from '../../services/billing/billing.models';

@Component({
    selector: 'app-billing-pricing',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslateModule],
    templateUrl: './billing-pricing.component.html',
    styleUrl: './billing-pricing.component.scss',
})
export class BillingPricingComponent implements OnInit {
    private readonly billing = inject(BillingService);

    priceList = signal<BillingPriceList | null>(null);
    loading = signal(true);
    saving = signal(false);
    saved = signal(false);
    error = signal<string | null>(null);

    // Bound as ILS (user enters ₪, we convert to/from agorot)
    baseFee = signal(0);
    callMin = signal(0);
    aiMin = signal(0);

    ngOnInit(): void {
        this.billing.getPriceList().subscribe({
            next: (pl) => {
                this.priceList.set(pl);
                this.baseFee.set(pl.base_fee_agorot / 100);
                this.callMin.set(pl.per_call_minute_agorot / 100);
                this.aiMin.set(pl.ai_fee_agorot / 100);
                this.loading.set(false);
            },
            error: () => { this.error.set('Failed to load price list.'); this.loading.set(false); },
        });
    }

    save(): void {
        if (this.saving()) return;
        this.saving.set(true);
        this.error.set(null);
        this.billing.updatePriceList({
            base_fee_agorot: Math.round(this.baseFee() * 100),
            per_call_minute_agorot: Math.round(this.callMin() * 100),
            ai_fee_agorot: Math.round(this.aiMin() * 100),
        }).subscribe({
            next: (pl) => {
                this.priceList.set(pl);
                this.saving.set(false);
                this.saved.set(true);
                setTimeout(() => this.saved.set(false), 3000);
            },
            error: () => { this.error.set('Failed to save price list.'); this.saving.set(false); },
        });
    }
}
