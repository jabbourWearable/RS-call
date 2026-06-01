import { Component } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { FooterComponent } from '../common/footer/footer.component';
import { HeaderComponent } from '../common/header/header.component';
import { SidebarComponent } from '../common/sidebar/sidebar.component';
import { FreePlanBannerComponent } from '../common/free-plan-banner/free-plan-banner.component';

@Component({
    selector: 'app-dashboard',
    imports: [RouterOutlet, HeaderComponent, SidebarComponent, FooterComponent, FreePlanBannerComponent],
    templateUrl: './dashboard.component.html',
    styleUrl: './dashboard.component.scss'
})
export class DashboardComponent {}