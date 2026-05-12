import { HttpInterceptorFn, HttpRequest, HttpHandlerFn, HttpErrorResponse } from '@angular/common/http';
import { inject } from '@angular/core';
import { Observable, catchError, finalize, shareReplay, switchMap, throwError } from 'rxjs';

import { AuthService } from '../services/auth/auth.service';
import { RefreshTokenResponse } from '../services/auth/auth.models';

// Module-scoped single-flight gate: when N requests receive 401 simultaneously,
// only one /auth/refresh fires; the others share its result. Reset on settlement
// (success or failure) so the next future 401 starts a fresh refresh cycle.
let inFlightRefresh$: Observable<RefreshTokenResponse> | null = null;

export const authInterceptor: HttpInterceptorFn = (
    req: HttpRequest<unknown>,
    next: HttpHandlerFn
) => {
    const authService = inject(AuthService);
    const token = authService.getAccessToken();

    const authReq = token
        ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } })
        : req;

    return next(authReq).pipe(
        catchError((error: HttpErrorResponse) => {
            if (
                error.status === 401 &&
                !req.url.includes('/auth/refresh') &&
                !authService.isAuthDead()
            ) {
                if (!inFlightRefresh$) {
                    inFlightRefresh$ = authService.refreshToken().pipe(
                        shareReplay({ bufferSize: 1, refCount: false }),
                        finalize(() => { inFlightRefresh$ = null; })
                    );
                }
                return inFlightRefresh$.pipe(
                    switchMap((refreshRes) => {
                        const retried = req.clone({
                            setHeaders: { Authorization: `Bearer ${refreshRes.access_token}` },
                        });
                        return next(retried);
                    }),
                    catchError((refreshErr) => throwError(() => refreshErr))
                );
            }
            return throwError(() => error);
        })
    );
};
