import { Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TranslatePipe } from '@ngx-translate/core';
import emailjs from '@emailjs/browser';
import { environment } from '../../../../environments/environment';

type FormState = 'idle' | 'loading' | 'success' | 'error';

@Component({
    selector: 'app-fp-contact',
    imports: [TranslatePipe, FormsModule],
    templateUrl: './fp-contact.component.html',
    styleUrl: './fp-contact.component.scss'
})
export class FpContactComponent {
    name = '';
    email = '';
    phone = '';
    message = '';
    state: FormState = 'idle';

    async send(): Promise<void> {
        if (!this.name.trim() || !this.email.trim() || !this.phone.trim()) return;

        this.state = 'loading';
        try {
            await emailjs.send(
                environment.emailjsServiceId,
                environment.emailjsContactTemplateId,
                {
                    from_name: this.name.trim(),
                    from_email: this.email.trim(),
                    phone: this.phone.trim(),
                    message: this.message.trim() || '—',
                },
                environment.emailjsPublicKey
            );
            this.state = 'success';
            this.name = '';
            this.email = '';
            this.phone = '';
            this.message = '';
        } catch {
            this.state = 'error';
        }
    }

    retry(): void {
        this.state = 'idle';
    }
}
