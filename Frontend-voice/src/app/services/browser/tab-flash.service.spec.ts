import { TestBed, fakeAsync, tick } from '@angular/core/testing';
import { PLATFORM_ID } from '@angular/core';
import { TranslateService } from '@ngx-translate/core';

import { TabFlashService } from './tab-flash.service';

// ── Helpers ───────────────────────────────────────────────────────────────────

const ORIGINAL_TITLE = 'Kolligent';
const ORIGINAL_FAVICON = '/favicon.ico';
const ALERT_TEXT = '📞 Incoming call';

function makeFaviconEl(href = ORIGINAL_FAVICON): HTMLLinkElement {
    let el = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    if (!el) {
        el = document.createElement('link');
        el.rel = 'icon';
        document.head.appendChild(el);
    }
    el.href = href;
    return el;
}

// ── Tests ──────────────────────────────────────────────────────────────────────

describe('TabFlashService', () => {
    let service: TabFlashService;
    let translateSpy: jasmine.SpyObj<TranslateService>;

    beforeEach(() => {
        translateSpy = jasmine.createSpyObj('TranslateService', ['instant']);
        translateSpy.instant.and.returnValue(ALERT_TEXT);

        TestBed.configureTestingModule({
            providers: [
                TabFlashService,
                { provide: TranslateService, useValue: translateSpy },
                { provide: PLATFORM_ID, useValue: 'browser' },
            ],
        });

        service = TestBed.inject(TabFlashService);

        document.title = ORIGINAL_TITLE;
        makeFaviconEl(ORIGINAL_FAVICON);
    });

    afterEach(() => {
        service.stop();
        document.title = ORIGINAL_TITLE;
        TestBed.resetTestingModule();
    });

    // ── C-1: stop() restores exact original document.title ───────────────────

    it('C-1: stop() restores document.title to the value at start() time', fakeAsync(() => {
        service.start();
        expect(service.isFlashing).toBeTrue();

        tick(1000); // one toggle cycle

        service.stop();
        expect(document.title).toBe(ORIGINAL_TITLE);
        expect(service.isFlashing).toBeFalse();
    }));

    // ── C-2: stop() restores exact original favicon href ────────────────────

    it('C-2: stop() restores the favicon href to the value at start() time', fakeAsync(() => {
        service.start();

        tick(1000); // favicon may have been swapped

        service.stop();
        const el = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
        expect(el?.href).toContain('favicon.ico');
    }));

    // ── C-3: double start() does not re-capture the alert title ─────────────

    it('C-3: a second start() while already flashing is a no-op (idempotent)', fakeAsync(() => {
        service.start();
        tick(1000); // title is now alert text

        // Second start() must not capture the alert text as the "original"
        service.start();
        service.stop();

        expect(document.title).toBe(ORIGINAL_TITLE); // restored to the true original
    }));

    // ── C-4: SSR — all methods are no-ops on the server ─────────────────────

    it('C-4: is a no-op on the server (non-browser PLATFORM_ID)', () => {
        TestBed.resetTestingModule();
        TestBed.configureTestingModule({
            providers: [
                TabFlashService,
                { provide: TranslateService, useValue: translateSpy },
                { provide: PLATFORM_ID, useValue: 'server' },
            ],
        });
        const serverService = TestBed.inject(TabFlashService);

        expect(serverService.isFlashing).toBeFalse();
        serverService.start();
        expect(serverService.isFlashing).toBeFalse(); // no-op
        serverService.stop(); // must not throw
    });

    // ── C-5: alert title comes from TranslateService ─────────────────────────

    it('C-5: toggles document.title using TranslateService for the alert text', fakeAsync(() => {
        service.start();
        tick(1000); // first toggle → alert
        expect(document.title).toBe(ALERT_TEXT);
        expect(translateSpy.instant).toHaveBeenCalledWith('LEAD_MANAGEMENT.TAB_ALERT_INCOMING');

        tick(1000); // second toggle → original
        expect(document.title).toBe(ORIGINAL_TITLE);

        service.stop();
    }));

    // ── C-6: no audio, no permission requested ────────────────────────────────

    it('C-6: no Notification API or AudioContext is used during flashing', fakeAsync(() => {
        const notificationSpy = spyOn(window as any, 'Notification');
        const audioCxSpy = spyOn(window as any, 'AudioContext');

        service.start();
        tick(3000);
        service.stop();

        expect(notificationSpy).not.toHaveBeenCalled();
        expect(audioCxSpy).not.toHaveBeenCalled();
    }));

    // ── stop() is idempotent ──────────────────────────────────────────────────

    it('stop() while not flashing is a no-op and does not throw', () => {
        expect(() => service.stop()).not.toThrow();
        expect(service.isFlashing).toBeFalse();
    });
});
