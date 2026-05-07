import {
    DestroyRef,
    inject,
    Injectable,
    PLATFORM_ID,
    signal,
    Signal,
} from '@angular/core';
import { isPlatformBrowser } from '@angular/common';
import { BehaviorSubject, Observable, filter, map, pairwise } from 'rxjs';

/**
 * Single source of truth for tab/window visibility, used by polling services
 * to suspend background traffic while the tab is hidden and to resume
 * promptly when it returns to the foreground.
 *
 * One DOM listener for the whole app; consumers read either the signal or
 * the observable depending on their context. SSR-safe (no-op on the server,
 * always reports visible).
 */
@Injectable({ providedIn: 'root' })
export class PageVisibilityService {

    private readonly _isVisible = signal<boolean>(true);
    private readonly _visible$: BehaviorSubject<boolean>;

    readonly isVisible: Signal<boolean> = this._isVisible.asReadonly();
    readonly visible$: Observable<boolean>;
    readonly becameVisible$: Observable<void>;

    constructor() {
        const platformId = inject(PLATFORM_ID);
        const isBrowser = isPlatformBrowser(platformId);
        const initial = isBrowser ? document.visibilityState !== 'hidden' : true;

        this._isVisible.set(initial);
        this._visible$ = new BehaviorSubject<boolean>(initial);
        this.visible$ = this._visible$.asObservable();

        this.becameVisible$ = this._visible$.pipe(
            pairwise(),
            filter(([prev, curr]) => !prev && curr),
            map(() => undefined)
        );

        if (!isBrowser) return;

        const onChange = () => {
            const visible = document.visibilityState !== 'hidden';
            this._isVisible.set(visible);
            this._visible$.next(visible);
        };
        document.addEventListener('visibilitychange', onChange);

        const destroyRef = inject(DestroyRef);
        destroyRef.onDestroy(() => {
            document.removeEventListener('visibilitychange', onChange);
            this._visible$.complete();
        });
    }
}
