import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { TranslateModule } from '@ngx-translate/core';

import { UserManagementComponent } from './user-management.component';

describe('UserManagementComponent', () => {
    beforeEach(async () => {
        await TestBed.configureTestingModule({
            imports: [UserManagementComponent, TranslateModule.forRoot()],
            providers: [
                provideHttpClient(),
                provideHttpClientTesting(),
                provideRouter([]),
            ],
        }).compileComponents();
    });

    it('should create', () => {
        const fixture = TestBed.createComponent(UserManagementComponent);
        expect(fixture.componentInstance).toBeTruthy();
    });

    it('starts with an empty users list before the AuthService responds', () => {
        const fixture = TestBed.createComponent(UserManagementComponent);
        expect(fixture.componentInstance.users).toEqual([]);
        expect(fixture.componentInstance.isLoading).toBeFalse();
    });
});
