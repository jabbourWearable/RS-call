import { Directive, ElementRef, Input, OnInit, OnDestroy } from '@angular/core';
import { TranslateService } from '@ngx-translate/core';
import flatpickr from 'flatpickr';
import { Hebrew } from 'flatpickr/dist/l10n/he';
import { Arabic } from 'flatpickr/dist/l10n/ar';
import { Subscription } from 'rxjs';
import type { Instance } from 'flatpickr/dist/types/instance';

@Directive({
    selector: 'input[fpDate], input[fpDatetime]',
    standalone: true,
})
export class FlatpickrDateDirective implements OnInit, OnDestroy {
    /** Present when the selector is fpDatetime — enables the time panel. */
    @Input() fpDatetime: '' | undefined;

    private instance: Instance | null = null;
    private langSub!: Subscription;

    private get withTime(): boolean {
        return this.fpDatetime !== undefined;
    }

    constructor(
        private el: ElementRef<HTMLInputElement>,
        private translate: TranslateService,
    ) {}

    ngOnInit(): void {
        // Defer so ngModel has time to write its initial value to input.value
        setTimeout(() => this.create(this.translate.currentLang || 'en'));

        this.langSub = this.translate.onLangChange.subscribe(({ lang }) => {
            const prev = this.el.nativeElement.value;
            this.instance?.destroy();
            this.create(lang);
            if (prev) this.instance?.setDate(prev, false);
        });
    }

    private locale(lang: string) {
        if (lang === 'he') return Hebrew;
        if (lang === 'ar') return Arabic;
        return undefined;
    }

    private create(lang: string): void {
        const el = this.el.nativeElement;
        const opts: flatpickr.Options.Options = {
            dateFormat: this.withTime ? 'Y-m-dTH:i' : 'Y-m-d',
            enableTime: this.withTime,
            allowInput: true,
            disableMobile: true,
            onChange: (_dates, dateStr) => {
                el.value = dateStr;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            },
        };
        const loc = this.locale(lang);
        if (loc) opts.locale = loc;
        this.instance = flatpickr(el, opts) as Instance;
    }

    ngOnDestroy(): void {
        this.instance?.destroy();
        this.langSub?.unsubscribe();
    }
}
