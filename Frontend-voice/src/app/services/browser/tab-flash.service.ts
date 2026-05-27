import { DestroyRef, inject, Injectable, PLATFORM_ID } from '@angular/core';
import { isPlatformBrowser } from '@angular/common';
import { TranslateService } from '@ngx-translate/core';

/**
 * Flashes the browser tab (title + favicon) to alert the agent that a call
 * is waiting while they are on another browser tab.
 *
 * Visual-only — no audio, no OS-level notification permission required.
 * Idempotent: start() / stop() may be called multiple times safely.
 * SSR-safe: all methods are no-ops on the server.
 */
@Injectable({ providedIn: 'root' })
export class TabFlashService {

    private readonly isBrowser: boolean;
    private _isFlashing = false;
    private flashTimer: ReturnType<typeof setInterval> | null = null;
    private originalTitle: string | null = null;
    private originalFaviconHref: string | null = null;
    private showingAlert = false;

    private alertFaviconUrl: string | null = null;

    constructor(private translate: TranslateService) {
        const platformId = inject(PLATFORM_ID);
        this.isBrowser = isPlatformBrowser(platformId);

        if (this.isBrowser) {
            inject(DestroyRef).onDestroy(() => this.stop());
        }
    }

    get isFlashing(): boolean {
        return this._isFlashing;
    }

    /** Begin flashing the tab title and favicon. Idempotent. */
    start(): void {
        if (!this.isBrowser || this._isFlashing) return;

        this.originalTitle = document.title;
        this.originalFaviconHref = this.getFaviconEl()?.href ?? null;
        this.alertFaviconUrl = this.alertFaviconUrl ?? this.buildAlertFavicon();
        this._isFlashing = true;
        this.showingAlert = false;

        this.flashTimer = setInterval(() => this.toggleFlash(), 1000);
    }

    /** Stop flashing and restore the original title and favicon. Idempotent. */
    stop(): void {
        if (!this.isBrowser || !this._isFlashing) return;

        if (this.flashTimer) {
            clearInterval(this.flashTimer);
            this.flashTimer = null;
        }

        if (this.originalTitle !== null) {
            document.title = this.originalTitle;
        }
        const faviconEl = this.getFaviconEl();
        if (faviconEl && this.originalFaviconHref !== null) {
            faviconEl.href = this.originalFaviconHref;
        }

        this._isFlashing = false;
        this.showingAlert = false;
        this.originalTitle = null;
        this.originalFaviconHref = null;
    }

    // ── Private helpers ───────────────────────────────────────────────────────

    private toggleFlash(): void {
        this.showingAlert = !this.showingAlert;
        const faviconEl = this.getFaviconEl();

        if (this.showingAlert) {
            document.title = this.translate.instant('LEAD_MANAGEMENT.TAB_ALERT_INCOMING');
            if (faviconEl && this.alertFaviconUrl) {
                faviconEl.href = this.alertFaviconUrl;
            }
        } else {
            document.title = this.originalTitle ?? '';
            if (faviconEl && this.originalFaviconHref !== null) {
                faviconEl.href = this.originalFaviconHref;
            }
        }
    }

    private getFaviconEl(): HTMLLinkElement | null {
        return document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    }

    /** Draws a small red-dot badge on a canvas and returns it as a data URL. */
    private buildAlertFavicon(): string {
        try {
            const canvas = document.createElement('canvas');
            canvas.width = 32;
            canvas.height = 32;
            const ctx = canvas.getContext('2d');
            if (!ctx) return this.originalFaviconHref ?? '';

            // Red circle
            ctx.beginPath();
            ctx.arc(16, 16, 14, 0, 2 * Math.PI);
            ctx.fillStyle = '#e53935';
            ctx.fill();

            // White phone glyph (minimal)
            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 18px sans-serif';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText('📞', 16, 17);

            return canvas.toDataURL('image/png');
        } catch {
            return this.originalFaviconHref ?? '';
        }
    }
}
