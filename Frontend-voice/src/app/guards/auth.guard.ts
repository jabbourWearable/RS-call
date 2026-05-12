import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';

import { AuthService } from '../services/auth/auth.service';

export const authGuard: CanActivateFn = () => {
    const authService = inject(AuthService);
    const router      = inject(Router);

    if (authService.getAccessToken()) {
        return true;
    }

    // Refresh already failed once this session — don't fire another
    // /auth/refresh on every guarded navigation; just bounce to sign-in.
    if (authService.isAuthDead()) {
        return of(router.createUrlTree(['/authentication/sign-in']));
    }

    // No access token in localStorage. Before giving up, try a silent
    // refresh using the HttpOnly refresh-token cookie. This covers hard
    // reloads, new tabs, and any case where the access token was cleared
    // but the 7-day refresh cookie is still valid — keeping the user
    // signed in for as long as they return within the refresh window.
    return authService.refreshToken().pipe(
        map(() => true),
        catchError(() => of(router.createUrlTree(['/authentication/sign-in'])))
    );
};
