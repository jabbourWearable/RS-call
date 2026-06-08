import { Component } from '@angular/core';
import { FpKeyFeaturesComponent } from '../common/fp-key-features/fp-key-features.component';
import { FpWidgetsComponent } from '../common/fp-widgets/fp-widgets.component';
import { FpFaqComponent } from '../common/fp-faq/fp-faq.component';
import { FpContactComponent } from '../common/fp-contact/fp-contact.component';
import { FpCtaComponent } from '../common/fp-cta/fp-cta.component';
import { FpBannerComponent } from '../common/fp-banner/fp-banner.component';
import { FpTrustComponent } from '../common/fp-trust/fp-trust.component';

@Component({
    selector: 'app-home',
    imports: [FpBannerComponent, FpTrustComponent, FpKeyFeaturesComponent, FpWidgetsComponent, FpFaqComponent, FpContactComponent, FpCtaComponent],
    templateUrl: './home.component.html',
    styleUrl: './home.component.scss'
})
export class HomeComponent {}
