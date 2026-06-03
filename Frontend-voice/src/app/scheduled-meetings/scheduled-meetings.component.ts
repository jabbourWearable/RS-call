import { Component, OnInit, OnDestroy, inject, signal, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { TranslateModule } from '@ngx-translate/core';
import { Subject, interval, takeUntil, switchMap, filter } from 'rxjs';
import { AuthService } from '../services/auth/auth.service';
import { ScheduledMeetingsService } from '../services/scheduled-meetings/scheduled-meetings.service';
import { MeetingEvent, MEETING_COLORS } from '../services/scheduled-meetings/scheduled-meetings.models';
import { MeetingFormComponent } from './meeting-form.component';
import { PageVisibilityService } from '../services/browser/page-visibility.service';

export type CalendarView = 'month' | 'week' | 'day';

// Meetings change rarely (a few times a day), so a slow backstop poll is plenty.
// It's also paused while the tab is hidden and refreshed instantly on return,
// and every save/delete already triggers an immediate reload.
const POLL_INTERVAL_MS = 30000;

const MONTH_NAMES = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
];

@Component({
    selector: 'app-scheduled-meetings',
    standalone: true,
    imports: [CommonModule, TranslateModule, MeetingFormComponent],
    templateUrl: './scheduled-meetings.component.html',
    styleUrls: ['./scheduled-meetings.component.scss'],
})
export class ScheduledMeetingsComponent implements OnInit, OnDestroy {
    private readonly authService  = inject(AuthService);
    private readonly meetingsSvc  = inject(ScheduledMeetingsService);
    private readonly cdr          = inject(ChangeDetectorRef);
    private readonly visibility   = inject(PageVisibilityService);
    private readonly destroy$     = new Subject<void>();
    private readonly reload$      = new Subject<void>();

    readonly isAdmin  = this.authService.currentUser()?.role === 'admin' || this.authService.currentUser()?.role === 'owner';
    mineOnly          = false;
    isLoading         = signal(false);
    truncated         = signal(false);
    showForm          = signal(false);
    formMode          = signal<'add' | 'edit'>('add');
    selectedMeeting   = signal<MeetingEvent | null>(null);
    prefillDate       = signal<string | null>(null);
    prefillTime       = signal<string | null>(null);

    // Calendar state
    currentView: CalendarView = 'month';
    viewDate: Date = new Date();
    weeks: Date[][] = [];
    monthDays: Date[] = [];
    timeSlots: string[] = [];
    weekDays: string[] = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

    // Expose MEETING_COLORS to template
    readonly MEETING_COLORS = MEETING_COLORS;

    /** Signal so template expressions re-evaluate when events load */
    events = signal<MeetingEvent[]>([]);

    /** Per-meeting horizontal layout for overlapping meetings (week/day side-by-side). */
    private layoutMap = new Map<string, { col: number; cols: number }>();
    /** Lead IDs of meetings that overlap at least one other meeting the same day. */
    private conflictSet = new Set<string>();

    constructor() {
        this.generateTimeSlots();
        this.generateView(this.currentView, this.viewDate);
    }

    ngOnInit(): void {
        this.reload$.pipe(
            switchMap(() => this.meetingsSvc.getScheduledMeetings({ mine: this.mineOnly || undefined })),
            takeUntil(this.destroy$),
        ).subscribe({
            next: (res) => {
                this.truncated.set(res.truncated);
                this._applyEvents(res.meetings);
                this.isLoading.set(false);
            },
            error: () => this.isLoading.set(false),
        });

        // Backstop poll — skip ticks while the tab is hidden (no point fetching
        // calendar data nobody is looking at).
        interval(POLL_INTERVAL_MS).pipe(
            filter(() => this.visibility.isVisible()),
            takeUntil(this.destroy$),
        ).subscribe(() => this.reload$.next());

        // Refresh immediately when the user returns to the tab, so they never
        // stare at stale data after the poll was paused.
        this.visibility.becameVisible$.pipe(takeUntil(this.destroy$)).subscribe(() => this.reload$.next());

        this.isLoading.set(true);
        this.reload$.next();
    }

    ngOnDestroy(): void {
        this.destroy$.next();
        this.destroy$.complete();
    }

    // ── Calendar view generation ──────────────────────────────────────────────

    generateView(view: CalendarView, date: Date): void {
        switch (view) {
            case 'month': this.generateMonthView(date); break;
            case 'week':  this.generateWeekView(date);  break;
            case 'day':   this.generateDayView(date);   break;
        }
    }

    generateMonthView(date: Date): void {
        const start = new Date(date.getFullYear(), date.getMonth(), 1);
        const end   = new Date(date.getFullYear(), date.getMonth() + 1, 0);
        this.weeks = [];
        this.monthDays = [];
        let week: Date[] = [];

        // Prefix days from previous month
        for (let day = start.getDay(); day > 0; day--) {
            const prevDate = new Date(start);
            prevDate.setDate(start.getDate() - day);
            week.push(prevDate);
            this.monthDays.push(prevDate);
        }

        // Current month days
        for (let day = 1; day <= end.getDate(); day++) {
            const currentDate = new Date(date.getFullYear(), date.getMonth(), day);
            this.monthDays.push(currentDate);
            week.push(currentDate);
            if (week.length === 7) {
                this.weeks.push(week);
                week = [];
            }
        }

        // Suffix days to fill last row (monthDays)
        for (let day = 1; this.monthDays.length % 7 !== 0; day++) {
            const nextDate = new Date(end);
            nextDate.setDate(end.getDate() + day);
            this.monthDays.push(nextDate);
        }

        // Suffix days to fill last week row
        for (let day = 1; week.length < 7 && week.length > 0; day++) {
            const nextDate = new Date(end);
            nextDate.setDate(end.getDate() + day);
            week.push(nextDate);
        }

        if (week.length > 0) {
            this.weeks.push(week);
        }
    }

    generateWeekView(date: Date): void {
        const startOfWeek = this._startOfWeek(date);
        this.monthDays = [];
        for (let day = 0; day < 7; day++) {
            const weekDate = new Date(startOfWeek);
            weekDate.setDate(startOfWeek.getDate() + day);
            this.monthDays.push(weekDate);
        }
    }

    generateDayView(date: Date): void {
        this.monthDays = [date];
    }

    generateTimeSlots(): void {
        this.timeSlots = [];
        for (let hour = 0; hour <= 23; hour++) {
            this.timeSlots.push(hour < 10 ? `0${hour}:00` : `${hour}:00`);
        }
    }

    switchToView(view: CalendarView): void {
        this.currentView = view;
        this.generateView(this.currentView, this.viewDate);
    }

    previous(): void {
        if (this.currentView === 'month') {
            this.viewDate = new Date(this.viewDate.getFullYear(), this.viewDate.getMonth() - 1, 1);
            this.generateMonthView(this.viewDate);
        } else if (this.currentView === 'week') {
            this.viewDate = new Date(this.viewDate);
            this.viewDate.setDate(this.viewDate.getDate() - 7);
            this.generateWeekView(this.viewDate);
        } else {
            this.viewDate = new Date(this.viewDate);
            this.viewDate.setDate(this.viewDate.getDate() - 1);
            this.generateDayView(this.viewDate);
        }
    }

    next(): void {
        if (this.currentView === 'month') {
            this.viewDate = new Date(this.viewDate.getFullYear(), this.viewDate.getMonth() + 1, 1);
            this.generateMonthView(this.viewDate);
        } else if (this.currentView === 'week') {
            this.viewDate = new Date(this.viewDate);
            this.viewDate.setDate(this.viewDate.getDate() + 7);
            this.generateWeekView(this.viewDate);
        } else {
            this.viewDate = new Date(this.viewDate);
            this.viewDate.setDate(this.viewDate.getDate() + 1);
            this.generateDayView(this.viewDate);
        }
    }

    viewToday(): void {
        this.viewDate = new Date();
        this.generateView(this.currentView, this.viewDate);
    }

    isSameDate(d1: Date, d2: Date): boolean {
        return (
            d1.getDate()     === d2.getDate()     &&
            d1.getMonth()    === d2.getMonth()     &&
            d1.getFullYear() === d2.getFullYear()
        );
    }

    isToday(date: Date): boolean {
        return this.isSameDate(date, new Date());
    }

    isCurrentMonth(date: Date): boolean {
        return (
            date.getMonth()    === this.viewDate.getMonth() &&
            date.getFullYear() === this.viewDate.getFullYear()
        );
    }

    get currentPeriodLabel(): string {
        if (this.currentView === 'day') {
            const d = this.viewDate;
            return `${d.getDate()} ${MONTH_NAMES[d.getMonth()]} ${d.getFullYear()}`;
        }
        if (this.currentView === 'week' && this.monthDays.length >= 7) {
            const first = this.monthDays[0];
            const last  = this.monthDays[6];
            const sameMonth = first.getMonth() === last.getMonth();
            if (sameMonth) {
                return `${first.getDate()} – ${last.getDate()} ${MONTH_NAMES[last.getMonth()]} ${last.getFullYear()}`;
            }
            return `${first.getDate()} ${MONTH_NAMES[first.getMonth()]} – ${last.getDate()} ${MONTH_NAMES[last.getMonth()]} ${last.getFullYear()}`;
        }
        // month (default)
        return `${MONTH_NAMES[this.viewDate.getMonth()]} ${this.viewDate.getFullYear()}`;
    }

    // ── Event helpers ─────────────────────────────────────────────────────────

    getEventsForDate(date: Date): MeetingEvent[] {
        return this.events().filter(m => this.isSameDate(new Date(m.meeting_at), date));
    }

    getEventsForDateTime(date: Date, slot: string): MeetingEvent[] {
        const slotHour = parseInt(slot.split(':')[0], 10);
        return this.events().filter(m => {
            const d = new Date(m.meeting_at);
            return this.isSameDate(d, date) && d.getHours() === slotHour;
        });
    }

    isPastEvent(meeting: MeetingEvent): boolean {
        return meeting.meeting_at < new Date().toISOString();
    }

    /** "HH:MM – HH:MM" when an end time is set, otherwise just "HH:MM". */
    formatEventTime(meeting: MeetingEvent): string {
        const pad = (n: number) => String(n).padStart(2, '0');
        const start = new Date(meeting.meeting_at);
        const startStr = `${pad(start.getHours())}:${pad(start.getMinutes())}`;
        if (!meeting.meeting_end_at) return startStr;
        const end = new Date(meeting.meeting_end_at);
        return `${startStr} – ${pad(end.getHours())}:${pad(end.getMinutes())}`;
    }

    /** Height of one hour row in the week/day time grid (matches the td `h-[50px]`). */
    readonly SLOT_HEIGHT_PX = 50;

    /** Minimum visible block height so very short / end-less meetings stay readable. */
    private readonly MIN_EVENT_PX = 22;

    /** Vertical offset (px) of the event inside its start-hour cell, from its start minute. */
    getEventTopPx(meeting: MeetingEvent): number {
        const start = new Date(meeting.meeting_at);
        return (start.getMinutes() / 60) * this.SLOT_HEIGHT_PX;
    }

    /** Block height (px) spanning start→end; falls back to a single chip when no end time. */
    getEventHeightPx(meeting: MeetingEvent): number {
        if (!meeting.meeting_end_at) return this.MIN_EVENT_PX;
        const start = new Date(meeting.meeting_at).getTime();
        const end   = new Date(meeting.meeting_end_at).getTime();
        const durationMin = (end - start) / 60000;
        return Math.max((durationMin / 60) * this.SLOT_HEIGHT_PX, this.MIN_EVENT_PX);
    }

    // ── Form actions ──────────────────────────────────────────────────────────

    toggleMineFilter(): void {
        this.mineOnly = !this.mineOnly;
        this.isLoading.set(true);
        this.reload$.next();
    }

    openAddForm(): void {
        this.formMode.set('add');
        this.selectedMeeting.set(null);
        this.prefillDate.set(null);
        this.prefillTime.set(null);
        this.showForm.set(true);
    }

    onFormSaved(): void {
        this.showForm.set(false);
        this.isLoading.set(true);
        this.reload$.next();
    }

    onFormDeleted(): void {
        this.showForm.set(false);
        this.isLoading.set(true);
        this.reload$.next();
    }

    onFormCancelled(): void {
        this.showForm.set(false);
    }

    onDateClick(date: Date, timeSlot?: string): void {
        this.formMode.set('add');
        this.selectedMeeting.set(null);
        const y = date.getFullYear();
        const m = String(date.getMonth() + 1).padStart(2, '0');
        const d = String(date.getDate()).padStart(2, '0');
        this.prefillDate.set(`${y}-${m}-${d}`);
        this.prefillTime.set(timeSlot ?? null);
        this.showForm.set(true);
    }

    onEventClick(meeting: MeetingEvent, $event: Event): void {
        $event.stopPropagation();
        this.formMode.set('edit');
        this.selectedMeeting.set(meeting);
        this.prefillDate.set(null);
        this.prefillTime.set(null);
        this.showForm.set(true);
    }

    // ── Private helpers ───────────────────────────────────────────────────────

    private _applyEvents(meetings: MeetingEvent[]): void {
        const seen = new Map<string, MeetingEvent>();
        meetings.forEach(m => seen.set(m.lead_id, m));
        const events = Array.from(seen.values());
        this._computeOverlapLayout(events);
        this.events.set(events);
        this.cdr.markForCheck();
    }

    // ── Overlap detection + side-by-side column layout ──────────────────────────

    private _eventStartMs(m: MeetingEvent): number {
        return new Date(m.meeting_at).getTime();
    }

    private _eventEndMs(m: MeetingEvent): number {
        if (m.meeting_end_at) return new Date(m.meeting_end_at).getTime();
        // Endless meetings get a nominal 30-min footprint for overlap purposes.
        return this._eventStartMs(m) + 30 * 60000;
    }

    private _computeOverlapLayout(events: MeetingEvent[]): void {
        this.layoutMap.clear();
        this.conflictSet.clear();

        // Conflicts are only meaningful within a single calendar day.
        const byDay = new Map<string, MeetingEvent[]>();
        for (const e of events) {
            const d = new Date(e.meeting_at);
            const key = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
            const arr = byDay.get(key);
            if (arr) arr.push(e);
            else byDay.set(key, [e]);
        }

        for (const dayEvents of byDay.values()) {
            const sorted = [...dayEvents].sort(
                (a, b) => this._eventStartMs(a) - this._eventStartMs(b)
                       || this._eventEndMs(a) - this._eventEndMs(b),
            );

            // Split the day into clusters of transitively-overlapping meetings.
            let cluster: MeetingEvent[] = [];
            let clusterEnd = -Infinity;
            const flush = () => {
                if (cluster.length) this._assignColumns(cluster);
                cluster = [];
                clusterEnd = -Infinity;
            };
            for (const e of sorted) {
                if (cluster.length && this._eventStartMs(e) >= clusterEnd) flush();
                cluster.push(e);
                clusterEnd = Math.max(clusterEnd, this._eventEndMs(e));
            }
            flush();
        }
    }

    /** Greedy column assignment within one overlap cluster. */
    private _assignColumns(cluster: MeetingEvent[]): void {
        const colEnd: number[] = [];   // last end time placed in each column
        const colOf = new Map<string, number>();
        for (const e of cluster) {
            const start = this._eventStartMs(e);
            let col = colEnd.findIndex(end => start >= end);
            if (col === -1) { col = colEnd.length; colEnd.push(0); }
            colEnd[col] = this._eventEndMs(e);
            colOf.set(e.lead_id, col);
        }
        const cols = colEnd.length;
        for (const e of cluster) {
            this.layoutMap.set(e.lead_id, { col: colOf.get(e.lead_id)!, cols });
            if (cols > 1) this.conflictSet.add(e.lead_id);
        }
    }

    /** True when this meeting overlaps another meeting the same day. */
    hasConflict(meeting: MeetingEvent): boolean {
        return this.conflictSet.has(meeting.lead_id);
    }

    /** Left edge of the event block — narrows + shifts when meetings overlap. */
    getColLeft(meeting: MeetingEvent): string {
        const l = this.layoutMap.get(meeting.lead_id);
        if (!l || l.cols <= 1) return '2px';
        return `calc(${(l.col * 100) / l.cols}% + 2px)`;
    }

    /** Width of the event block — a fraction of the column when meetings overlap. */
    getColWidth(meeting: MeetingEvent): string {
        const l = this.layoutMap.get(meeting.lead_id);
        if (!l || l.cols <= 1) return 'calc(100% - 4px)';
        return `calc(${100 / l.cols}% - 3px)`;
    }

    private _startOfWeek(date: Date): Date {
        const start = new Date(date);
        const day = start.getDay(); // 0 = Sunday
        start.setDate(start.getDate() - day);
        return start;
    }
}
