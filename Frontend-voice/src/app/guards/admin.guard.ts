import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

import { AuthService } from '../services/auth/auth.service';

export const adminGuard: CanActivateFn = () => {
    const authService = inject(AuthService);
    const router = inject(Router);
    const user = authService.currentUser();
    if (user?.role === 'admin' || user?.role === 'owner') {
        return true;
    }
    return router.createUrlTree(['/dashboard']);
};
