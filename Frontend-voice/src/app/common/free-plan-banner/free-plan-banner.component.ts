import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslatePipe } from '@ngx-translate/core';
import emailjs from '@emailjs/browser';

import { environment } from '../../../environments/environment';
import { OrgSettingsService } from '../../services/org-settings/org-settings.service';
import { AuthService } from '../../services/auth/auth.service';

type FormState = 'idle' | 'loading' | 'success' | 'error';

/**
 * Free-plan dashboard banner + upgrade-request form (feature 032).
 *
 * Shown only when the signed-in user's org is on the Free plan. The request is
 * delivered by EmailJS — the same account/template the landing-page signup form
 * uses — so it lands in the same inbox as new-signup leads.
 */
@Component({
    selector: 'app-free-plan-banner',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslatePipe],
    templateUrl: './free-plan-banner.component.html',
})
export class FreePlanBannerComponent implements OnInit {
    private readonly orgSettings = inject(OrgSettingsService);
    private readonly auth = inject(AuthService);

    /** True once we've confirmed the org is on Free. */
    readonly isFree = signal(false);
    readonly dismissed = signal(false);
    readonly minutesRemaining = signal<number | null>(null);
    readonly minutesUsed = signal<number | null>(null);
    readonly minutesAllowance = signal<number | null>(null);

    readonly formOpen = signal(false);
    readonly state = signal<FormState>('idle');

    // Locked (read-only) — identity of the requester.
    orgName = '';
    contactName = '';

    // Editable fields.
    phone = '';          // required
    agents = '';         // optional — range bucket, like the landing-page form
    extraComments = '';  // optional

    readonly agentRanges = ['1', '2-5', '5-10', '10-20', '21+'];

    private contactEmail = '';
    private orgId = '';
    private userId = '';

    ngOnInit(): void {
        this.orgSettings.get().subscribe({
            next: (s) => {
                if (s.plan !== 'free') return;
                this.isFree.set(true);
                this.orgName = s.org_name ?? '';
                this.minutesRemaining.set(s.free_minutes_remaining ?? null);
                this.minutesUsed.set(s.free_minutes_used ?? null);
                this.minutesAllowance.set(s.free_call_minutes_allowance ?? null);
                const user = this.auth.currentUser();
                this.contactName = user?.full_name ?? '';
                this.contactEmail = user?.email ?? '';
                this.userId = user?.user_id ?? '';
                this.orgId = user?.org_id ?? s.org_id ?? '';
            },
            error: () => { /* non-critical — hide the banner on failure */ },
        });
    }

    openForm(): void {
        this.state.set('idle');
        this.formOpen.set(true);
    }

    closeForm(): void {
        this.formOpen.set(false);
    }

    dismiss(): void {
        this.dismissed.set(true);
    }

    /** Phone is the only required editable field; org/contact are locked & prefilled. */
    get canSubmit(): boolean {
        return !!this.orgName.trim() && !!this.contactName.trim() && !!this.phone.trim();
    }

    async submit(): Promise<void> {
        if (!this.canSubmit) return;
        this.state.set('loading');
        try {
            // Reuse the landing-page signup template, mapping our fields onto
            // the variables that template already renders, with a clear marker
            // that this is an upgrade request from an existing Free account.
            const note = this.extraComments.trim();
            await emailjs.send(
                environment.emailjsServiceId,
                environment.emailjsTemplateId,
                {
                    from_name: this.contactName.trim(),
                    phone: this.phone.trim(),
                    agents: this.agents || '—',
                    business_type: 'UPGRADE REQUEST (existing Free account)',
                    comments:
                        `Upgrade request from Free account "${this.orgName.trim()}". ` +
                        `Contact: ${this.contactName.trim()}` +
                        (this.contactEmail ? ` <${this.contactEmail}>` : '') +
                        `. Org ID: ${this.orgId || '—'}. User ID: ${this.userId || '—'}.` +
                        (note ? ` Notes: ${note}` : ''),
                },
                environment.emailjsPublicKey,
            );
            this.state.set('success');
        } catch {
            this.state.set('error');
        }
    }

    retry(): void {
        this.state.set('idle');
    }
}
