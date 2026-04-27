import { Component, computed, inject, OnInit, signal } from '@angular/core';
import { CommonModule, DatePipe, SlicePipe } from '@angular/common';
import { TranslateModule } from '@ngx-translate/core';

import { BillingService } from '../../services/billing/billing.service';
import {
    AIUsageLine,
    BillingSummary,
    CallUsageLine,
    LineItemsResponse,
    PhoneNumberLine,
} from '../../services/billing/billing.models';

@Component({
    selector: 'app-billing-usage',
    standalone: true,
    imports: [CommonModule, DatePipe, SlicePipe, TranslateModule],
    templateUrl: './billing-usage.component.html',
    styleUrl: './billing-usage.component.scss',
})
export class BillingUsageComponent implements OnInit {
    private readonly billing = inject(BillingService);

    summary = signal<BillingSummary | null>(null);
    loading = signal(true);
    error = signal<string | null>(null);

    callLines = signal<LineItemsResponse<CallUsageLine> | null>(null);
    aiLines = signal<LineItemsResponse<AIUsageLine> | null>(null);
    numberLines = signal<LineItemsResponse<PhoneNumberLine> | null>(null);

    callsExpanded = signal(false);
    aiExpanded = signal(false);
    numbersExpanded = signal(false);

    callsLoading = signal(false);
    aiLoading = signal(false);
    numbersLoading = signal(false);

    periodLabel = computed(() => {
        const s = this.summary();
        if (!s) return '';
        const date = new Date(s.period_start_utc);
        return new Intl.DateTimeFormat('default', {
            year: 'numeric',
            month: 'long',
            timeZone: s.org_timezone,
        }).format(date);
    });

    ils(agorot: number): string {
        return '₪' + (agorot / 100).toFixed(2);
    }

    ngOnInit(): void {
        this.billing.getSummary().subscribe({
            next: (s) => { this.summary.set(s); this.loading.set(false); },
            error: () => { this.error.set('Failed to load billing summary.'); this.loading.set(false); },
        });
    }

    toggleCalls(): void {
        const next = !this.callsExpanded();
        this.callsExpanded.set(next);
        if (next && !this.callLines()) {
            this.callsLoading.set(true);
            this.billing.getLineItems('calls').subscribe({
                next: (r) => { this.callLines.set(r); this.callsLoading.set(false); },
                error: () => this.callsLoading.set(false),
            });
        }
    }

    toggleAI(): void {
        const next = !this.aiExpanded();
        this.aiExpanded.set(next);
        if (next && !this.aiLines()) {
            this.aiLoading.set(true);
            this.billing.getLineItems('ai').subscribe({
                next: (r) => { this.aiLines.set(r); this.aiLoading.set(false); },
                error: () => this.aiLoading.set(false),
            });
        }
    }

    toggleNumbers(): void {
        const next = !this.numbersExpanded();
        this.numbersExpanded.set(next);
        if (next && !this.numberLines()) {
            this.numbersLoading.set(true);
            this.billing.getLineItems('numbers').subscribe({
                next: (r) => { this.numberLines.set(r); this.numbersLoading.set(false); },
                error: () => this.numbersLoading.set(false),
            });
        }
    }
}
