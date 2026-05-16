import { Injectable, signal, computed, OnDestroy } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, Subscription, interval, of } from 'rxjs';
import { switchMap, catchError, filter, tap } from 'rxjs';

import { environment } from '../../../environments/environment';
import { PageVisibilityService } from '../browser/page-visibility.service';
import { AuthService } from '../auth/auth.service';
import { LiveEventsService } from '../live-events/live-events.service';
import { InboundCallNotificationEvent } from '../live-events/live-events.models';

export interface InboundNotificationItem {
    notification_id: string;
    kind: string;
    caller_display: string;
    campaign_name: string | null;
    lead_id: string | null;
    call_id: string | null;
    unknown_id: string | null;
    created_at: string;
    read_at: string | null;
}

export interface InboundNotificationsResponse {
    unread_count: number;
    items: InboundNotificationItem[];
}

export interface UnknownInboundItem {
    unknown_id: string;
    caller_phone: string | null;
    caller_phone_domestic: string | null;
    to_phone: string;
    received_at: string;
    call_duration_sec: number | null;
    outcome: string | null;
    converted_to_lead_id: string | null;
}

@Injectable({ providedIn: 'root' })
export class InboundNotificationsService implements OnDestroy {

    private pollSub: Subscription | null = null;
    private visibilitySub: Subscription | null = null;
    private signedOutSub: Subscription | null = null;
    private liveSub: Subscription | null = null;

    // Set of notification_ids already rendered this session. Intersection of
    // the live SSE channel and the 3-min backstop poll dedups against this.
    // See specs/020-redis-integration/research.md R6.
    private readonly renderedIds = new Set<string>();

    private readonly _items = signal<InboundNotificationItem[]>([]);
    private readonly _unreadCount = signal<number>(0);

    readonly items = this._items.asReadonly();
    readonly unreadCount = this._unreadCount.asReadonly();
    readonly hasUnread = computed(() => this._unreadCount() > 0);

    constructor(
        private http: HttpClient,
        private pageVisibility: PageVisibilityService,
        private auth: AuthService,
        private liveEvents: LiveEventsService,
    ) {}

    refresh(): Observable<InboundNotificationsResponse> {
        return this.http
            .get<InboundNotificationsResponse>(
                `${environment.apiUrl}/calls/inbound-notifications?limit=10`,
                { withCredentials: true }
            )
            .pipe(tap((res) => this.applyResponse(res)));
    }

    start(): void {
        if (this.pollSub) return;
        if (this.auth.isAuthDead()) return;

        // Stop polling the moment auth dies — no point hitting an endpoint
        // that will only return 401 until the user signs back in.
        this.signedOutSub ??= this.auth.signedOut$.subscribe(() => this.stop());

        // Fire once immediately so the bell reflects truth on page load.
        this.refresh().pipe(catchError(() => of(null))).subscribe((res) => {
            if (res) this.applyResponse(res);
        });

        // Backstop poll cadence. Feature 020-redis-integration (Phase 1) made
        // the SSE channel the primary delivery path; feature 021-redis-cache-and-lock
        // (FR-013) slowed this backstop from 3 min to 10 min — it now only
        // catches notifications produced during a brief live-channel outage.
        this.pollSub = interval(environment.inboundNotificationsPollIntervalMs)
            .pipe(
                switchMap(() =>
                    this.pageVisibility.isVisible()
                        ? this.refresh().pipe(catchError(() => of(null)))
                        : of(null)
                )
            )
            .subscribe((res) => {
                if (res) this.applyResponse(res);
            });

        this.visibilitySub = this.pageVisibility.becameVisible$.subscribe(() => {
            this.refresh().pipe(catchError(() => of(null))).subscribe((res) => {
                if (res) this.applyResponse(res);
            });
        });

        // Subscribe to the live channel. On any inbound.call.notification we
        // have not yet rendered, re-fetch the canonical list (user-scoped) so
        // the panel updates within seconds rather than 3 minutes.
        this.liveSub = this.liveEvents.events$
            .pipe(
                filter((ev): ev is InboundCallNotificationEvent => ev.type === 'inbound.call.notification'),
            )
            .subscribe((ev) => {
                if (this.renderedIds.has(ev.notification_id)) return;
                // We don't know if THIS user got a row (org-scoped channel);
                // the canonical /inbound-notifications endpoint is user-scoped,
                // so a refresh is the source of truth.
                this.refresh()
                    .pipe(catchError(() => of(null)))
                    .subscribe((res) => {
                        if (res) this.applyResponse(res);
                    });
            });
    }

    stop(): void {
        this.pollSub?.unsubscribe();
        this.pollSub = null;
        this.visibilitySub?.unsubscribe();
        this.visibilitySub = null;
        this.signedOutSub?.unsubscribe();
        this.signedOutSub = null;
        this.liveSub?.unsubscribe();
        this.liveSub = null;
        this.renderedIds.clear();
    }

    markRead(notificationId: string): Observable<any> {
        return this.http.post(
            `${environment.apiUrl}/calls/inbound-notifications/${notificationId}/read`,
            {},
            { withCredentials: true }
        );
    }

    markAllRead(): Observable<any> {
        return this.http.post(
            `${environment.apiUrl}/calls/inbound-notifications/mark-all-read`,
            {},
            { withCredentials: true }
        );
    }

    dismiss(notificationId: string): Observable<any> {
        return this.http.delete(
            `${environment.apiUrl}/calls/inbound-notifications/${notificationId}`,
            { withCredentials: true }
        );
    }

    clearAll(readOnly = false): Observable<any> {
        const q = readOnly ? '?read_only=true' : '';
        return this.http.delete(
            `${environment.apiUrl}/calls/inbound-notifications${q}`,
            { withCredentials: true }
        );
    }

    listUnknownInbounds(includeConverted = false): Observable<UnknownInboundItem[]> {
        const q = includeConverted ? '?include_converted=true' : '';
        return this.http.get<UnknownInboundItem[]>(
            `${environment.apiUrl}/calls/unknown-inbounds${q}`,
            { withCredentials: true }
        );
    }

    private applyResponse(res: InboundNotificationsResponse): void {
        this._items.set(res.items);
        this._unreadCount.set(res.unread_count);
        // Track every rendered notification_id so a subsequent live event for
        // the same row is treated as already-seen.
        for (const item of res.items) {
            this.renderedIds.add(item.notification_id);
        }
    }

    ngOnDestroy(): void {
        this.stop();
    }
}
