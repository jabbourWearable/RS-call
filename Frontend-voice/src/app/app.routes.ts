import { Routes } from '@angular/router';
import { NotFoundComponent } from './not-found/not-found.component';
import { ComingSoonComponent } from './coming-soon/coming-soon.component';
import { AuthenticationComponent } from './authentication/authentication.component';
import { SignInComponent } from './authentication/sign-in/sign-in.component';
import { RecoverWhatsappComponent } from './authentication/recover-whatsapp/recover-whatsapp.component';
import { ConfirmEmailComponent } from './authentication/confirm-email/confirm-email.component';
import { LockScreenComponent } from './authentication/lock-screen/lock-screen.component';
import { LogoutComponent } from './authentication/logout/logout.component';
import { DashboardComponent } from './dashboard/dashboard.component';
import { RealEstateAgentComponent } from './main-dashboard/real-estate-agent/real-estate-agent.component';
import { CContactsComponent as AppContactsComponent } from './contacts/contacts.component';
import { CLeadsComponent as AppLeadsComponent } from './leads/leads.component';
import { CampaignsComponent } from './campaigns/campaigns.component';
import { CampaignOverviewComponent } from './campaigns/campaign-overview/campaign-overview.component';
import { LeadManagementComponent } from './lead-management/lead-management.component';
import { AppSettingsComponent } from './app-settings/app-settings.component';
import { GeneralSettingsComponent } from './app-settings/general-settings/general-settings.component';
import { UserManagementComponent } from './app-settings/user-management/user-management.component';
import { PhoneNumbersComponent } from './app-settings/phone-numbers/phone-numbers.component';
import { BillingUsageComponent } from './dashboard/billing-usage/billing-usage.component';
import { SettingsComponent } from './settings/settings.component';
import { AccountSettingsComponent } from './settings/account-settings/account-settings.component';
import { ChangePasswordComponent } from './settings/change-password/change-password.component';
import { ConnectionsComponent } from './settings/connections/connections.component';
import { PrivacyPolicyComponent } from './settings/privacy-policy/privacy-policy.component';
import { TermsConditionsComponent } from './settings/terms-conditions/terms-conditions.component';
import { authGuard } from './guards/auth.guard';
import { adminGuard } from './guards/admin.guard';
import { ScheduledMeetingsComponent } from './scheduled-meetings/scheduled-meetings.component';


export const routes: Routes = [
    {path: '', redirectTo: 'authentication/sign-in', pathMatch: 'full'},
    {
        path: 'dashboard',
        component: DashboardComponent,
        canActivate: [authGuard],
        children: [
            {path: '', component: RealEstateAgentComponent},
            {path: 'contacts', component: AppContactsComponent},
            {path: 'leads', component: AppLeadsComponent},
            {path: 'campaigns', component: CampaignsComponent},
            {path: 'campaigns/:id/overview', component: CampaignOverviewComponent},
            {path: 'lead-management', component: LeadManagementComponent},
            {path: 'scheduled-meetings', component: ScheduledMeetingsComponent},
            {
                path: 'app-settings',
                component: AppSettingsComponent,
                children: [
                    { path: '', redirectTo: 'general-settings', pathMatch: 'full' },
                    { path: 'general-settings', component: GeneralSettingsComponent },
                    { path: 'phone-numbers', component: PhoneNumbersComponent },
                    { path: 'user-management', component: UserManagementComponent },

                ]
            },
            { path: 'billing-usage', component: BillingUsageComponent, canActivate: [adminGuard] },

            {
                path: 'settings',
                component: SettingsComponent,
                children: [
                    {path: '', component: AccountSettingsComponent},
                    {path: 'change-password', component: ChangePasswordComponent},
                    {path: 'connections', component: ConnectionsComponent},
                    {path: 'privacy-policy', component: PrivacyPolicyComponent},
                    {path: 'terms-conditions', component: TermsConditionsComponent}
                ]
            }
        ]
    },
    {
        path: 'authentication',
        component: AuthenticationComponent,
        children: [
            {path: '', component: SignInComponent},
            {path: 'sign-in', component: SignInComponent},
            {path: 'sign-up', redirectTo: 'sign-in', pathMatch: 'full'},
            {path: 'forgot-password', component: RecoverWhatsappComponent},
            {path: 'reset-password', component: RecoverWhatsappComponent},
            {path: 'confirm-email', component: ConfirmEmailComponent},
            {path: 'lock-screen', component: LockScreenComponent},
            {path: 'logout', component: LogoutComponent}
        ]
    },
    {path: 'coming-soon', component: ComingSoonComponent},
    {path: '**', component: NotFoundComponent}
];
