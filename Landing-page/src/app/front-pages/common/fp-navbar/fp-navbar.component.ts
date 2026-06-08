import { NgClass } from '@angular/common';
import { Component, HostListener } from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';
import { TranslatePipe } from '@ngx-translate/core';
import { LangSwitcherComponent } from '../lang-switcher/lang-switcher.component';
import { SignupModalService } from '../../../services/signup-modal.service';
import { environment } from '../../../../environments/environment';

@Component({
    selector: 'app-fp-navbar',
    imports: [RouterLink, RouterLinkActive, NgClass, TranslatePipe, LangSwitcherComponent],
    templateUrl: './fp-navbar.component.html',
    styleUrl: './fp-navbar.component.scss'
})
export class FpNavbarComponent {
    readonly loginUrl = `${environment.appUrl}/authentication`;

    constructor(private signupModalService: SignupModalService) {}

    openSignup(): void {
        this.signupModalService.open('nav');
    }

    classApplied = false;
    toggleClass() {
        this.classApplied = !this.classApplied;
    }

    isSticky = false;
    @HostListener('window:scroll')
    checkScroll() {
        const scrollPosition = window.scrollY || document.documentElement.scrollTop || document.body.scrollTop || 0;
        this.isSticky = scrollPosition >= 50;
    }
}
