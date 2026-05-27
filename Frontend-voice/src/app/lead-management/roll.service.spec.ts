import { TestBed } from '@angular/core/testing';
import { BehaviorSubject, of, Subject, throwError } from 'rxjs';
import { Call } from '@twilio/voice-sdk';

import { RollService } from './roll.service';
import { LeadManagementService } from '../services/lead-management/lead-management.service';
import { TwilioVoiceService } from './twilio-voice.service';
import { PageVisibilityService } from '../services/browser/page-visibility.service';
import { AuthService } from '../services/auth/auth.service';
import { TabFlashService } from '../services/browser/tab-flash.service';

// ── Helpers ───────────────────────────────────────────────────────────────────

function makeRollStatusOk(overrides: Partial<{
    roll_active: boolean; roll_paused: boolean;
    calls_made: number; calls_answered: number;
    calls_no_answer: number; leads_remaining: number;
}> = {}) {
    return {
        campaign_id: 'campaign-1',
        roll_active: true,
        roll_paused: false,
        pause_reason: null,
        calls_made: 0,
        calls_answered: 0,
        calls_no_answer: 0,
        leads_remaining: 5,
        current_call_id: null,
        current_lead: null,
        ...overrides,
    };
}

// ── Tests ──────────────────────────────────────────────────────────────────────

describe('RollService', () => {
    let service: RollService;
    let lmSpy: jasmine.SpyObj<LeadManagementService>;
    let twilioSpy: jasmine.SpyObj<TwilioVoiceService>;
    let tabFlashSpy: jasmine.SpyObj<TabFlashService>;

    const signedOut$ = new Subject<void>();
    const becameVisible$ = new Subject<void>();
    const incomingSubj = new BehaviorSubject<Call | null>(null);
    const visibleSubj = new BehaviorSubject<boolean>(true);

    beforeEach(() => {
        lmSpy = jasmine.createSpyObj('LeadManagementService', [
            'getRollStatus', 'startRoll', 'stopRoll', 'getTwilioToken',
        ]);
        twilioSpy = jasmine.createSpyObj('TwilioVoiceService', [
            'initialize', 'hangup', 'destroy', 'setMute', 'toggleMute', 'sendDigits',
        ], {
            incoming$: incomingSubj.asObservable(),
            isMuted$: new BehaviorSubject<boolean>(false).asObservable(),
            state$: new BehaviorSubject<string>('unregistered').asObservable(),
            hasActiveCall: false,
        });
        tabFlashSpy = jasmine.createSpyObj('TabFlashService', ['start', 'stop'], {
            isFlashing: false,
        });

        const pageVisibilityStub = {
            isVisible: () => visibleSubj.getValue(),
            visible$: visibleSubj.asObservable(),
            becameVisible$: becameVisible$.asObservable(),
        };

        TestBed.configureTestingModule({
            providers: [
                RollService,
                { provide: LeadManagementService, useValue: lmSpy },
                { provide: TwilioVoiceService, useValue: twilioSpy },
                { provide: PageVisibilityService, useValue: pageVisibilityStub },
                { provide: TabFlashService, useValue: tabFlashSpy },
                { provide: AuthService, useValue: { signedOut$: signedOut$.asObservable() } },
            ],
        });

        service = TestBed.inject(RollService);
    });

    afterEach(() => {
        incomingSubj.next(null);
        visibleSubj.next(true);
        TestBed.resetTestingModule();
    });

    // ── Poll-error resilience (FR-009, contract R-5) ─────────────────────────

    describe('poll error resilience (FR-009)', () => {
        beforeEach(() => {
            // Simulate a roll already active (bypass startRoll flow)
            (service as any)['activeCampaignId'] = 'campaign-1';
            lmSpy.stopRoll.and.returnValue(of(undefined as any));
        });

        it('tolerates a single failed poll — does not call stopRoll and keeps the roll active', () => {
            lmSpy.getRollStatus.and.returnValue(throwError(() => new Error('network blip')));

            (service as any)['pollRollStatus'](true);

            expect(lmSpy.stopRoll).not.toHaveBeenCalled();
            expect((service as any)['activeCampaignId']).toBe('campaign-1');
        });

        it('resets the failure counter after a successful poll, keeping the roll alive', () => {
            lmSpy.getRollStatus.and.returnValue(throwError(() => new Error('blip')));
            (service as any)['pollRollStatus'](true); // failure 1 — tolerated

            // Success poll resets the counter
            lmSpy.getRollStatus.and.returnValue(of(makeRollStatusOk()));
            (service as any)['pollRollStatus'](true);

            expect(lmSpy.stopRoll).not.toHaveBeenCalled();
            expect((service as any)['consecutivePollFailures']).toBe(0);
        });

        it('tears down the roll on two consecutive poll failures', () => {
            lmSpy.getRollStatus.and.returnValue(throwError(() => new Error('sustained error')));

            (service as any)['pollRollStatus'](true); // failure 1 — tolerated
            expect(lmSpy.stopRoll).not.toHaveBeenCalled();

            (service as any)['pollRollStatus'](true); // failure 2 — tears down
            expect(lmSpy.stopRoll).toHaveBeenCalledWith('campaign-1');
        });

        it('requires a new pair of failures after recovery before tearing down again', () => {
            lmSpy.getRollStatus.and.returnValue(throwError(() => new Error('blip')));
            (service as any)['pollRollStatus'](true); // failure 1

            // Recover
            lmSpy.getRollStatus.and.returnValue(of(makeRollStatusOk()));
            (service as any)['pollRollStatus'](true); // success — counter reset

            // One more failure after recovery must again be tolerated
            lmSpy.getRollStatus.and.returnValue(throwError(() => new Error('blip2')));
            (service as any)['pollRollStatus'](true);
            expect(lmSpy.stopRoll).not.toHaveBeenCalled();
        });
    });

    // ── Tab flash orchestration (FR-008, contract R-1/R-2/R-3) ───────────────

    describe('tab flash orchestration (FR-008)', () => {
        beforeEach(() => {
            // Reset spy call records after constructor's initial emission (shouldFlash=false → stop()).
            tabFlashSpy.start.calls.reset();
            tabFlashSpy.stop.calls.reset();
        });

        it('R-1: starts flash when a call connects while the tab is hidden', () => {
            visibleSubj.next(false); // tab goes hidden
            incomingSubj.next({} as Call); // call connects

            expect(tabFlashSpy.start).toHaveBeenCalled();
            expect(tabFlashSpy.stop).not.toHaveBeenCalled();
        });

        it('R-2: stops flash when the tab becomes visible (agent returns)', () => {
            visibleSubj.next(false);
            incomingSubj.next({} as Call); // start flashing
            tabFlashSpy.start.calls.reset();

            visibleSubj.next(true); // agent returns to tab
            expect(tabFlashSpy.stop).toHaveBeenCalled();
        });

        it('R-2: stops flash when the call ends (incoming$ → null)', () => {
            visibleSubj.next(false);
            incomingSubj.next({} as Call); // call connects → flash starts

            incomingSubj.next(null); // call ends
            expect(tabFlashSpy.stop).toHaveBeenCalled();
        });

        it('R-3: does NOT flash when a call connects while the tab is visible', () => {
            visibleSubj.next(true); // tab visible
            incomingSubj.next({} as Call); // call connects

            expect(tabFlashSpy.start).not.toHaveBeenCalled();
        });
    });
});
