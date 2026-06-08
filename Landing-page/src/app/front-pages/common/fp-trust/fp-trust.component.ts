import { Component } from '@angular/core';
import { NgClass } from '@angular/common';
import { TranslatePipe } from '@ngx-translate/core';

/**
 * Honest trust strip shown directly under the hero.
 *
 * No customer logos or testimonials (we have none yet) — these are true,
 * product-level trust signals only. Each pillar maps to a `TRUST.<KEY>.*`
 * i18n entry. Background tints reuse the same classes as fp-key-features so
 * Tailwind keeps them in the build.
 */
@Component({
    selector: 'app-fp-trust',
    imports: [NgClass, TranslatePipe],
    templateUrl: './fp-trust.component.html',
})
export class FpTrustComponent {
    readonly pillars = [
        { key: 'HEBREW', icon: 'translate', bg: 'bg-primary-100' },
        { key: 'CLOUD', icon: 'cloud_done', bg: 'bg-purple-100' },
        { key: 'FAST', icon: 'bolt', bg: 'bg-orange-100' },
        { key: 'FLEX', icon: 'verified_user', bg: 'bg-primary-100' },
    ];
}
