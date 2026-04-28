import { Component } from '@angular/core';
import { NgClass } from '@angular/common';
import { TranslatePipe } from '@ngx-translate/core';

@Component({
    selector: 'app-fp-faq',
    imports: [NgClass, TranslatePipe],
    templateUrl: './fp-faq.component.html',
    styleUrl: './fp-faq.component.scss'
})
export class FpFaqComponent {

    openSectionIndex = 0;

    toggleSection(index: number): void {
        this.openSectionIndex = this.openSectionIndex === index ? -1 : index;
    }

    isSectionOpen(index: number): boolean {
        return this.openSectionIndex === index;
    }
}
