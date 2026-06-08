import { Injectable } from '@angular/core';
import { Subject } from 'rxjs';
import { AnalyticsService } from './analytics.service';

/** Where the visitor clicked to open the signup modal. */
export type SignupSource = 'hero' | 'nav' | 'final_cta' | 'unknown';

@Injectable({ providedIn: 'root' })
export class SignupModalService {
    private _open$ = new Subject<void>();
    readonly open$ = this._open$.asObservable();

    constructor(private analytics: AnalyticsService) {}

    open(source: SignupSource = 'unknown'): void {
        this.analytics.track('signup_modal_open', { source });
        this._open$.next();
    }
}
