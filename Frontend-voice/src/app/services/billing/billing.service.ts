import { inject, Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../../environments/environment';
import {
    AIUsageLine,
    BillingPriceList,
    BillingPriceListUpdate,
    BillingSummary,
    CallUsageLine,
    LineItemsResponse,
    LineItemType,
    PhoneNumberLine,
} from './billing.models';

@Injectable({ providedIn: 'root' })
export class BillingService {
    private readonly http = inject(HttpClient);
    private readonly base = `${environment.apiUrl}/billing`;

    getSummary(): Observable<BillingSummary> {
        return this.http.get<BillingSummary>(`${this.base}/summary`);
    }

    getLineItems(type: 'calls', page?: number, size?: number): Observable<LineItemsResponse<CallUsageLine>>;
    getLineItems(type: 'ai', page?: number, size?: number): Observable<LineItemsResponse<AIUsageLine>>;
    getLineItems(type: 'numbers', page?: number, size?: number): Observable<LineItemsResponse<PhoneNumberLine>>;
    getLineItems(type: LineItemType, page = 1, size = 50): Observable<LineItemsResponse<unknown>> {
        const params = new HttpParams()
            .set('type', type)
            .set('page', page)
            .set('size', size);
        return this.http.get<LineItemsResponse<unknown>>(`${this.base}/line-items`, { params });
    }

    getPriceList(): Observable<BillingPriceList> {
        return this.http.get<BillingPriceList>(`${this.base}/price-list`);
    }

    updatePriceList(payload: BillingPriceListUpdate): Observable<BillingPriceList> {
        return this.http.put<BillingPriceList>(`${this.base}/price-list`, payload);
    }
}
