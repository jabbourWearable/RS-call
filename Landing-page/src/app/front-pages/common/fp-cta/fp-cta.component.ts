import { Component } from '@angular/core';
import { TranslatePipe } from '@ngx-translate/core';
import { environment } from '../../../../environments/environment';

@Component({
    selector: 'app-fp-cta',
    imports: [TranslatePipe],
    templateUrl: './fp-cta.component.html',
    styleUrl: './fp-cta.component.scss'
})
export class FpCtaComponent {
    readonly registerUrl = `${environment.appUrl}/authentication/sign-up`;
}
