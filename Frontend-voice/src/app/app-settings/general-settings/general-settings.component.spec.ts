import { TestBed } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { TranslateModule } from '@ngx-translate/core';
import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import { GeneralSettingsComponent } from './general-settings.component';
import { AuthService } from '../../services/auth/auth.service';
import { OrgSettingsService } from '../../services/org-settings/org-settings.service';
import { OrgSettings } from '../../services/org-settings/org-settings.models';

const STUB_SETTINGS: OrgSettings = {
    org_id: 'org-1',
    org_name: 'Acme',
    plan: 'free',
    bus_type: 'Real Estate',
    max_phone_numbers: 2,
    num_agents: 1,
    timezone: 'Asia/Jerusalem',
    timezone_is_default: true,
};

class OrgSettingsServiceStub {
    update = jasmine.createSpy('update').and.returnValue(
        of({ ...STUB_SETTINGS, timezone: 'UTC', timezone_is_default: false })
    );
    get = jasmine.createSpy('get').and.returnValue(of(STUB_SETTINGS));
}

class AuthServiceStub {
    currentUser = () => ({
        user_id: 'u',
        org_id: 'o',
        email: '',
        full_name: '',
        role: 'admin' as const,
        is_active: true,
        last_login_at: null,
        created_at: '',
        org_timezone: 'Asia/Jerusalem',
    });
    getOrgTimezone = () => 'Asia/Jerusalem';
    fetchCurrentUser = jasmine.createSpy('fetchCurrentUser').and.returnValue(of({}));
}

describe('GeneralSettingsComponent', () => {
    let orgSvc: OrgSettingsServiceStub;
    let auth: AuthServiceStub;

    beforeEach(async () => {
        orgSvc = new OrgSettingsServiceStub();
        auth = new AuthServiceStub();
        await TestBed.configureTestingModule({
            imports: [
                GeneralSettingsComponent,
                FormsModule,
                TranslateModule.forRoot(),
            ],
            providers: [
                provideHttpClient(),
                provideRouter([]),
                { provide: OrgSettingsService, useValue: orgSvc },
                { provide: AuthService, useValue: auth },
            ],
        }).compileComponents();
    });

    it('should create', () => {
        const fixture = TestBed.createComponent(GeneralSettingsComponent);
        expect(fixture.componentInstance).toBeTruthy();
    });

    it('exposes the curated zones from TimezoneService', () => {
        const fixture = TestBed.createComponent(GeneralSettingsComponent);
        const component = fixture.componentInstance;
        expect(component.curatedZones[0]).toBe('Asia/Jerusalem');
    });

    it('save() PATCHes the timezone and refreshes the user-context payload', () => {
        const fixture = TestBed.createComponent(GeneralSettingsComponent);
        const component = fixture.componentInstance;
        fixture.detectChanges(); // triggers loadSettings via ngOnInit

        component.enterEdit();
        component.editTimezone = 'UTC';
        component.save();

        expect(orgSvc.update).toHaveBeenCalledWith(
            jasmine.objectContaining({ timezone: 'UTC' })
        );
        expect(auth.fetchCurrentUser).toHaveBeenCalledTimes(1);
        expect(component.settings?.timezone).toBe('UTC');
        expect(component.settings?.timezone_is_default).toBeFalse();
    });

    it('save() also refreshes the user when only the default-marker flips', () => {
        const fixture = TestBed.createComponent(GeneralSettingsComponent);
        const component = fixture.componentInstance;
        fixture.detectChanges();

        component.enterEdit();
        // Same value as the current default — but saving still flips the flag
        // (US3-AC2) so the user context payload should refresh.
        component.editTimezone = 'Asia/Jerusalem';
        component.save();

        expect(orgSvc.update).toHaveBeenCalledWith(
            jasmine.objectContaining({ timezone: 'Asia/Jerusalem' })
        );
        expect(auth.fetchCurrentUser).toHaveBeenCalledTimes(1);
    });

    it('save() rejects an obviously-invalid timezone before hitting the API', () => {
        const fixture = TestBed.createComponent(GeneralSettingsComponent);
        const component = fixture.componentInstance;
        fixture.detectChanges();

        component.enterEdit();
        component.editTimezone = 'Mars/Olympus_Mons';
        component.save();

        expect(orgSvc.update).not.toHaveBeenCalled();
        expect(component.validationError.length).toBeGreaterThan(0);
    });
});
