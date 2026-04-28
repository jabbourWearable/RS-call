import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TranslatePipe } from '@ngx-translate/core';
import { environment } from '../../../../environments/environment';

@Component({
    selector: 'app-fp-footer',
    imports: [RouterLink, TranslatePipe],
    templateUrl: './fp-footer.component.html',
    styleUrl: './fp-footer.component.scss'
})
export class FpFooterComponent {
    readonly registerUrl = `${environment.appUrl}/authentication/sign-up`;
}
