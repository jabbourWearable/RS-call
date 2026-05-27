import { Injectable, signal } from '@angular/core';

/** Minimal auto-dismissing toast service. Holds at most one active message at a time. */
@Injectable({ providedIn: 'root' })
export class ToastService {

    private readonly AUTO_DISMISS_MS = 4000;
    private dismissTimer: ReturnType<typeof setTimeout> | null = null;

    readonly message = signal<string>('');

    show(i18nKey: string): void {
        if (this.dismissTimer) {
            clearTimeout(this.dismissTimer);
        }
        this.message.set(i18nKey);
        this.dismissTimer = setTimeout(() => {
            this.dismiss();
        }, this.AUTO_DISMISS_MS);
    }

    dismiss(): void {
        if (this.dismissTimer) {
            clearTimeout(this.dismissTimer);
            this.dismissTimer = null;
        }
        this.message.set('');
    }
}
