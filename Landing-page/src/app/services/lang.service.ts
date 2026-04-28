import { Injectable, Inject, PLATFORM_ID } from '@angular/core';
import { isPlatformBrowser } from '@angular/common';
import { TranslateService } from '@ngx-translate/core';

export interface Language {
    code: string;
    label: string;
    flag: string;
    dir: 'ltr' | 'rtl';
}

@Injectable({ providedIn: 'root' })
export class LangService {
    readonly languages: Language[] = [
        { code: 'he', label: 'עברית',   flag: '🇮🇱', dir: 'rtl' },
        { code: 'en', label: 'English',  flag: '🇺🇸', dir: 'ltr' },
        { code: 'ar', label: 'العربية', flag: '🇸🇦', dir: 'rtl' },
    ];

    currentLang = 'he';

    constructor(
        private translate: TranslateService,
        @Inject(PLATFORM_ID) private platformId: Object
    ) {}

    initialize() {
        const saved = isPlatformBrowser(this.platformId)
            ? (localStorage.getItem('kolligent_lang') ?? 'he')
            : 'he';
        this.applyLanguage(saved);
    }

    setLanguage(code: string) {
        this.applyLanguage(code);
        if (isPlatformBrowser(this.platformId)) {
            localStorage.setItem('kolligent_lang', code);
        }
    }

    get current(): Language {
        return this.languages.find(l => l.code === this.currentLang) ?? this.languages[0];
    }

    private applyLanguage(code: string) {
        this.currentLang = code;
        this.translate.use(code);
        const lang = this.languages.find(l => l.code === code);
        if (lang && isPlatformBrowser(this.platformId)) {
            document.documentElement.setAttribute('dir', lang.dir);
            document.documentElement.setAttribute('lang', code);
        }
    }
}
