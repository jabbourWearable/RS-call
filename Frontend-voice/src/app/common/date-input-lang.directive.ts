import { Directive, HostBinding, OnInit, OnDestroy } from '@angular/core';
import { TranslateService, LangChangeEvent } from '@ngx-translate/core';
import { Subscription } from 'rxjs';

@Directive({
    selector: 'input[type=date], input[type=time], input[type=datetime-local]',
    standalone: true,
})
export class DateInputLangDirective implements OnInit, OnDestroy {
    @HostBinding('attr.lang') lang = '';
    private sub!: Subscription;

    constructor(private translate: TranslateService) {}

    ngOnInit(): void {
        this.lang = this.translate.currentLang || this.translate.defaultLang || 'en';
        this.sub = this.translate.onLangChange.subscribe(
            (e: LangChangeEvent) => (this.lang = e.lang)
        );
    }

    ngOnDestroy(): void {
        this.sub?.unsubscribe();
    }
}
