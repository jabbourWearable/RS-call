# Design: "Hang Out" for Auto Dialer

**Date:** 2026-05-26  
**Branch:** 025-fix-call-action-timing  
**Status:** Approved

## Problem

During an auto-dialer (roll) session, the agent has no way to disconnect from the current call without ending the entire roll. The only button available is "End Auto Dialer", which stops everything (destroys Twilio device, stops all polling, cancels the roll on the backend).

The agent needs to be able to hang up the current call (disconnect from the client) while keeping the auto-dialer running so it can proceed to the next lead.

## Solution

Add a "Hang Out" button in the right panel (lead-detail call controls area) that:
1. Disconnects the agent's WebRTC leg via `twilioService.hangup()`
2. Terminates the backend conference via the existing `/{call_id}/hangup` endpoint
3. Leaves the roll active — the roll polling detects the call completed, pauses, and the status gate appears for the agent to update the lead status before the next call

## Transcript & AI Guarantee

The post-call workflow (transcript → AI analysis) is triggered entirely by Twilio's recording webhook (`POST /api/v1/calls/recording-webhook`), which fires automatically when the conference ends — regardless of who disconnects. "Hang Out" terminates the conference the same way the client hanging up would. **No backend changes are needed.**

## Architecture

Frontend-only change. No new API endpoints, no schema changes, no new dependencies.

## Component Changes

### `lead-detail.component.ts`

- Add `@Input() rollCallActive = false` — true when `rollStats.currentLead.callStatus === 'in_progress'`
- Add `@Output() callHungOut = new EventEmitter<string | null>()`
- Add `isHangingOut = false` — optimistically disables the button after click to prevent double-tap
- Add `hangOut()` method:
  ```ts
  hangOut(): void {
      this.twilioService.hangup();
      this.isHangingOut = true;
      this.callHungOut.emit(this.activeCallId);
  }
  ```
- Reset `isHangingOut = false` in `ngOnChanges` when lead changes (defensive cleanup)

### `lead-detail.component.html`

Call controls section gains a new branch at the top of the `@if` chain:

| Condition | Button shown |
|-----------|-------------|
| `isRollActive && rollCallActive` | **Hang Out** (orange, disabled while `isHangingOut`) |
| `isRollActive && !rollCallActive` | Call button (disabled, existing behaviour) |
| `!isRollActive && isCallActive` | Hang Up (existing) |
| `!isRollActive && !isCallActive` | Call button (existing) |

### `lead-management.component.ts`

- Add getter:
  ```ts
  get rollCallActive(): boolean {
      return this.rollStats?.currentLead?.callStatus === 'in_progress';
  }
  ```
- Add `onCallHungOut(callId: string | null)` handler:
  ```ts
  onCallHungOut(callId: string | null): void {
      const effectiveCallId = callId ?? this.rollService.rollStats?.currentCallId ?? null;
      if (effectiveCallId) {
          this.lmService.hangupCall(effectiveCallId)
              .pipe(takeUntil(this.destroy$))
              .subscribe({ ... });
      }
  }
  ```
  Same pattern as `onCallEnded` — but does **not** call `stopRoll`.

### `lead-management.component.html`

Add to `<app-lead-detail>`:
```html
[rollCallActive]="rollCallActive"
(callHungOut)="onCallHungOut($event)"
```

### i18n

One new key in `en.json`, `he.json`, `ar.json`:

| Key | en | he | ar |
|-----|----|----|----|
| `LEAD_MANAGEMENT.BTN_HANG_OUT` | Hang Out | נתק | إنهاء المكالمة |

## Flow After "Hang Out"

```
Agent clicks "Hang Out"
  → button disables (isHangingOut = true)
  → twilioService.hangup() — WebRTC disconnects
  → onCallHungOut emits → hangupCall(callId) → backend terminates conference
  → Twilio fires recording webhook automatically
  → recording-webhook → transcript job → AI analysis  (unchanged, automatic)
  → roll polling (~9 s) sees call completed → roll_paused = true
  → status gate (orange banner) appears
  → agent updates lead status → roll proceeds to next lead
```

## What Does NOT Change

- "End Auto Dialer" button — behaviour unchanged (stops the entire roll)
- Backend endpoints — no new endpoints, no changes to existing ones
- Transcript / AI pipeline — webhook-driven, fires automatically
- Roll polling interval — unchanged (9 s)
- Manual call flow — unchanged

## Out of Scope

- Mute support during roll calls (separate feature)
- A keyboard shortcut for "Hang Out"
