import {
    AfterViewInit,
    ChangeDetectionStrategy,
    Component,
    ElementRef,
    Injector,
    Input,
    OnDestroy,
    OnInit,
    Signal,
    ViewChild,
    computed,
    effect,
    inject,
    runInInjectionContext,
    signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { TranslateModule } from '@ngx-translate/core';

import { LoadingSpinnerComponent } from './loading-spinner.component';
import { LoadingStateService } from './loading-state.service';
import { LOADING_REVEAL_THRESHOLD_MS, LoadingPhase, TabLoadingState } from './loading-state.types';

type DisplayMode = 'content' | 'loading' | 'still-working' | 'error' | 'offline';

@Component({
    selector: 'app-loading-shell',
    standalone: true,
    imports: [CommonModule, TranslateModule, LoadingSpinnerComponent],
    templateUrl: './loading-shell.component.html',
    styleUrl: './loading-shell.component.scss',
    changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoadingShellComponent implements OnInit, AfterViewInit, OnDestroy {
    @Input({ required: true }) routeKey!: string;

    @ViewChild('retryButton') private retryButton?: ElementRef<HTMLButtonElement>;

    private readonly loadingState = inject(LoadingStateService);
    private readonly injector = inject(Injector);

    /** Tick used to re-evaluate the reveal threshold without polling continuously. */
    private readonly tick = signal(0);
    private revealTimer: ReturnType<typeof setTimeout> | null = null;
    private viewReady = false;
    private lastFocusedPhase: LoadingPhase | null = null;

    state!: Signal<TabLoadingState>;
    mode!: Signal<DisplayMode>;
    spinnerLabel!: Signal<string>;

    ngOnInit(): void {
        this.state = this.loadingState.state(this.routeKey);

        this.mode = computed<DisplayMode>(() => {
            const s = this.state();
            // Read the tick so the computed re-runs when the reveal-threshold timer fires.
            this.tick();

            switch (s.phase) {
                case 'idle':
                case 'loaded':
                    return 'content';
                case 'still-working':
                    return 'still-working';
                case 'error':
                    return 'error';
                case 'offline':
                    return 'offline';
                case 'loading': {
                    if (s.startedAt == null) return 'content';
                    const elapsed = Date.now() - s.startedAt;
                    if (elapsed < LOADING_REVEAL_THRESHOLD_MS) {
                        this.scheduleReveal(LOADING_REVEAL_THRESHOLD_MS - elapsed);
                        return 'content';
                    }
                    return 'loading';
                }
            }
        });

        this.spinnerLabel = computed(() =>
            this.state().phase === 'still-working' ? 'LOADING.STILL_WORKING' : 'LOADING.LOADING',
        );

        // Move keyboard focus to the Retry button when entering error / offline.
        runInInjectionContext(this.injector, () => {
            effect(() => {
                const phase = this.state().phase;
                if (!this.viewReady) return;
                if ((phase === 'error' || phase === 'offline') && phase !== this.lastFocusedPhase) {
                    queueMicrotask(() => this.retryButton?.nativeElement.focus());
                }
                this.lastFocusedPhase = phase;
            });
        });
    }

    ngAfterViewInit(): void {
        this.viewReady = true;
    }

    ngOnDestroy(): void {
        if (this.revealTimer != null) {
            clearTimeout(this.revealTimer);
            this.revealTimer = null;
        }
    }

    onRetry(): void {
        this.loadingState.retry(this.routeKey);
    }

    private scheduleReveal(delayMs: number): void {
        if (this.revealTimer != null) return;
        this.revealTimer = setTimeout(() => {
            this.revealTimer = null;
            this.tick.update((v) => v + 1);
        }, Math.max(0, delayMs));
    }
}
