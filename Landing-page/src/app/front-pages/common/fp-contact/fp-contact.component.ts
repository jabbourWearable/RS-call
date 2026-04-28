import { Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TranslatePipe } from '@ngx-translate/core';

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

    send(): void {
        const text = `New contact from landing page:\nName: ${this.name}\nEmail: ${this.email}\nPhone: ${this.phone}\nMessage: ${this.message}`;
        const url = `https://wa.me/972509444706?text=${encodeURIComponent(text)}`;
        window.open(url, '_blank');
    }
}
