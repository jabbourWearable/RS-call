import { Component } from '@angular/core';
import { TranslatePipe } from '@ngx-translate/core';
import { SignupModalService } from '../../../services/signup-modal.service';

@Component({
    selector: 'app-fp-cta',
    imports: [TranslatePipe],
    templateUrl: './fp-cta.component.html',
    styleUrl: './fp-cta.component.scss'
})
export class FpCtaComponent {
    constructor(private signupModalService: SignupModalService) {}

    openSignup(): void {
        this.signupModalService.open('final_cta');
    }
}
