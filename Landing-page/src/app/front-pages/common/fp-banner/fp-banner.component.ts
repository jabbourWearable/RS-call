import { Component } from '@angular/core';
import { TranslatePipe } from '@ngx-translate/core';
import { SignupModalService } from '../../../services/signup-modal.service';

@Component({
    selector: 'app-fp-banner',
    imports: [TranslatePipe],
    templateUrl: './fp-banner.component.html',
    styleUrl: './fp-banner.component.scss'
})
export class FpBannerComponent {
    constructor(private signupModalService: SignupModalService) {}

    openSignup(): void {
        this.signupModalService.open('hero');
    }
}
