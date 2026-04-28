import { Component, ElementRef, HostListener } from '@angular/core';
import { NgClass } from '@angular/common';
import { LangService } from '../../../services/lang.service';

@Component({
    selector: 'app-lang-switcher',
    imports: [NgClass],
    templateUrl: './lang-switcher.component.html',
    styleUrl: './lang-switcher.component.scss'
})
export class LangSwitcherComponent {
    isOpen = false;

    constructor(
        public langService: LangService,
        private el: ElementRef
    ) {}

    toggle() {
        this.isOpen = !this.isOpen;
    }

    select(code: string) {
        this.langService.setLanguage(code);
        this.isOpen = false;
    }

    @HostListener('document:click', ['$event.target'])
    onClickOutside(target: EventTarget | null) {
        if (target && !this.el.nativeElement.contains(target)) {
            this.isOpen = false;
        }
    }
}
