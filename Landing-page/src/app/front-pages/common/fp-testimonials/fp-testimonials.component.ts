import { Component } from '@angular/core';
import { TranslatePipe } from '@ngx-translate/core';

@Component({
    selector: 'app-fp-testimonials',
    imports: [TranslatePipe],
    templateUrl: './fp-testimonials.component.html',
    styleUrl: './fp-testimonials.component.scss'
})
export class FpTestimonialsComponent {}
