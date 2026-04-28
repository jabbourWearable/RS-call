import { Component } from '@angular/core';
import { TranslatePipe } from '@ngx-translate/core';
import { environment } from '../../../../environments/environment';

@Component({
    selector: 'app-fp-banner',
    imports: [TranslatePipe],
    templateUrl: './fp-banner.component.html',
    styleUrl: './fp-banner.component.scss'
})
export class FpBannerComponent {
    readonly registerUrl = `${environment.appUrl}/authentication/sign-up`;
}
