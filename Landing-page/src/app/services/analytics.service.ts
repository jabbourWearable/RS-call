import { Injectable } from '@angular/core';
import { environment } from '../../environments/environment';

/**
 * Provider-agnostic analytics scaffold.
 *
 * Spec 012 shipped the landing page with no third-party tracking, so by
 * default NO pixel and NO external request leaves the page. This service is
 * the funnel instrumentation point; `dispatch()` is the single place to wire a
 * real provider (GA4 / Meta Pixel / a first-party endpoint) when you're ready.
 *
 * Wired funnel events: `signup_modal_open` → `signup_submit` →
 * `signup_success` / `signup_error`. Props never include PII (no name/phone/email).
 */
@Injectable({ providedIn: 'root' })
export class AnalyticsService {
    /** Record a funnel event. Safe to call from anywhere; never throws. */
    track(event: string, props: Record<string, unknown> = {}): void {
        this.dispatch(event, props);
    }

    /**
     * The one integration point. Swap the body to forward events to a real
     * sink. A runtime hook (`window.__analytics`) lets you plug a provider in
     * without rebuilding; otherwise events log to the console in dev and are a
     * no-op in production.
     */
    private dispatch(event: string, props: Record<string, unknown>): void {
        if (typeof window === 'undefined') return;

        const sink = (window as unknown as {
            __analytics?: (event: string, props: Record<string, unknown>) => void;
        }).__analytics;

        if (typeof sink === 'function') {
            try {
                sink(event, props);
            } catch {
                /* analytics must never break the page */
            }
            return;
        }

        if (!environment.production) {
            console.debug('[analytics]', event, props);
        }
        // Production with no sink configured → intentional no-op.
    }
}
