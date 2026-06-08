import { Component, OnInit, OnDestroy, HostListener } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslatePipe } from '@ngx-translate/core';
import { Subscription } from 'rxjs';
import emailjs from '@emailjs/browser';
import { SignupModalService } from '../../../services/signup-modal.service';
import { AnalyticsService } from '../../../services/analytics.service';
import { environment } from '../../../../environments/environment';

type FormState = 'idle' | 'loading' | 'success' | 'error';

@Component({
    selector: 'app-fp-signup-modal',
    imports: [CommonModule, FormsModule, TranslatePipe],
    templateUrl: './fp-signup-modal.component.html',
    styleUrl: './fp-signup-modal.component.scss'
})
export class FpSignupModalComponent implements OnInit, OnDestroy {
    isVisible = false;
    state: FormState = 'idle';

    name = '';
    phone = '';
    agents = '';
    businessType = '';
    comments = '';

    private sub!: Subscription;

    readonly agentRanges = ['1', '2-5', '5-10', '10-20', '21+'];

    readonly businessTypes = [
        'BT_REALESTATE', 'BT_INSURANCE', 'BT_FINANCE',
        'BT_TELECOM', 'BT_RETAIL', 'BT_MARKETING', 'BT_OTHER'
    ];

    constructor(
        private signupModalService: SignupModalService,
        private analytics: AnalyticsService,
    ) {}

    ngOnInit(): void {
        this.sub = this.signupModalService.open$.subscribe(() => this.open());
    }

    ngOnDestroy(): void {
        this.sub.unsubscribe();
    }

    open(): void {
        this.isVisible = true;
        document.body.style.overflow = 'hidden';
    }

    close(): void {
        this.isVisible = false;
        document.body.style.overflow = '';
        if (this.state === 'success') {
            this.resetForm();
        }
    }

    onBackdropClick(event: MouseEvent): void {
        if ((event.target as HTMLElement).classList.contains('modal-backdrop')) {
            this.close();
        }
    }

    @HostListener('document:keydown.escape')
    onEscape(): void {
        if (this.isVisible) this.close();
    }

    async submit(): Promise<void> {
        if (!this.name.trim() || !this.phone.trim() || !this.agents) return;

        // Non-PII funnel props only — never log name/phone.
        const props = { agents: this.agents, businessType: this.businessType || 'none' };
        this.analytics.track('signup_submit', props);

        this.state = 'loading';
        try {
            await emailjs.send(
                environment.emailjsServiceId,
                environment.emailjsTemplateId,
                {
                    from_name: this.name.trim(),
                    phone: this.phone.trim(),
                    agents: this.agents,
                    business_type: this.businessType || '—',
                    comments: this.comments.trim() || '—',
                },
                environment.emailjsPublicKey
            );
            this.state = 'success';
            this.analytics.track('signup_success', props);
        } catch {
            this.state = 'error';
            this.analytics.track('signup_error', props);
        }
    }

    retry(): void {
        this.state = 'idle';
    }

    private resetForm(): void {
        this.name = '';
        this.phone = '';
        this.agents = '';
        this.businessType = '';
        this.comments = '';
        this.state = 'idle';
    }
}
