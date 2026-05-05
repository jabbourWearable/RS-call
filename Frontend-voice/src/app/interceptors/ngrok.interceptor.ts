import { HttpInterceptorFn } from '@angular/common/http';

export const ngrokInterceptor: HttpInterceptorFn = (req, next) => {
    if (req.url.includes('ngrok-free.dev') || req.url.includes('ngrok.io')) {
        return next(req.clone({ setHeaders: { 'ngrok-skip-browser-warning': 'true' } }));
    }
    return next(req);
};
