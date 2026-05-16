import { Component, computed, Inject, PLATFORM_ID, Renderer2, Signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { isPlatformBrowser, NgClass } from '@angular/common';
import { TranslateModule, TranslateService } from '@ngx-translate/core';
import { ToggleService } from './toggle.service';
import { AuthService } from '../../services/auth/auth.service';
import { CurrentUser } from '../../services/auth/auth.models';
import {
    InboundNotificationItem,
    InboundNotificationsService,
} from '../../services/notifications/inbound-notifications.service';
import { LiveEventsService } from '../../services/live-events/live-events.service';
import { OrgDatePipe } from '../../services/timezone/org-date.pipe';

@Component({
    selector: 'app-header',
    imports: [RouterLink, NgClass, TranslateModule, OrgDatePipe],
    templateUrl: './header.component.html',
    styleUrl: './header.component.scss'
})
export class HeaderComponent {

    readonly notifItems: Signal<readonly InboundNotificationItem[]>;
    readonly notifUnread: Signal<number>;

    isSidebarVisible = true;
    currentLang: string = 'en';

    currentUser!: Signal<CurrentUser | null>;
    isAdmin!: Signal<boolean>;

    get userInitials(): string {
        const user = this.currentUser();
        if (!user?.full_name) return '?';
        return user.full_name
            .split(' ')
            .filter(Boolean)
            .map((n: string) => n[0].toUpperCase())
            .slice(0, 2)
            .join('');
    }

    languages = [
        { code: 'en', label: 'English', flag: 'images/flags/usa.svg' },
        { code: 'ar', label: 'العربية', flag: 'images/flags/saudi-arabia.svg' },
        { code: 'he', label: 'עברית',   flag: 'images/flags/israel.svg' },
    ];

    constructor(
        @Inject(PLATFORM_ID) private platformId: Object,
        public toggleService: ToggleService,
        private renderer: Renderer2,
        private translate: TranslateService,
        private authService: AuthService,
        private router: Router,
        private inboundNotifs: InboundNotificationsService,
        private liveEvents: LiveEventsService,
    ) {
        this.currentUser = this.authService.currentUser;
        this.isAdmin = computed(() => {
            const role = this.currentUser()?.role;
            return role === 'admin' || role === 'owner';
        });
        this.notifItems = this.inboundNotifs.items;
        this.notifUnread = this.inboundNotifs.unreadCount;
        this.translate.addLangs(['en', 'ar', 'he']);
        this.translate.setFallbackLang('en');
    }

    ngOnInit(): void {
        // Initialize theme and direction on component load
        this.toggleService.initializeTheme();
        const saved = localStorage.getItem('trezo_lang') || 'en';
        this.changeLanguage(saved);
        if (isPlatformBrowser(this.platformId)) {
            this.inboundNotifs.start();
            this.liveEvents.start();
        }
    }

    onNotificationClick(item: InboundNotificationItem): void {
        if (!item.read_at) {
            this.inboundNotifs.markRead(item.notification_id).subscribe({
                next: () => this.inboundNotifs.refresh().subscribe(),
                error: () => { /* non-fatal */ },
            });
        }
        this.buttonStates['notificationsMenuBtn'] = false;
        if (item.lead_id) {
            this.router.navigate(['/dashboard/lead-management'], {
                queryParams: { lead_id: item.lead_id },
            });
        }
    }

    markAllNotificationsRead(): void {
        this.inboundNotifs.markAllRead().subscribe({
            next: () => this.inboundNotifs.refresh().subscribe(),
            error: () => { /* non-fatal */ },
        });
    }

    dismissNotification(event: Event, item: InboundNotificationItem): void {
        event.stopPropagation();
        this.inboundNotifs.dismiss(item.notification_id).subscribe({
            next: () => this.inboundNotifs.refresh().subscribe(),
            error: () => { /* non-fatal */ },
        });
    }

    clearAllNotifications(): void {
        this.inboundNotifs.clearAll().subscribe({
            next: () => this.inboundNotifs.refresh().subscribe(),
            error: () => { /* non-fatal */ },
        });
    }

    changeLanguage(lang: string): void {
        this.currentLang = lang;
        this.translate.use(lang);
        localStorage.setItem('trezo_lang', lang);
        const isRtl = lang === 'ar' || lang === 'he';
        document.documentElement.setAttribute('dir', isRtl ? 'rtl' : 'ltr');
        document.documentElement.setAttribute('lang', lang);
        this.buttonStates['languageMenuButton'] = false;
    }

    // Toggle theme between light and dark
    toggleTheme() {
        this.toggleService.toggleTheme();
    }

    // Toggle direction between LTR and RTL
    toggleDirection() {
        this.toggleService.toggleDirection();
    }

    // Toggle boyd class between sidebar-hidden and sidebar-show
    toggleSidebar() {
        this.isSidebarVisible = !this.isSidebarVisible;
        // Add or remove the 'sidebar-hidden' class on the <body> element
        if (this.isSidebarVisible) {
            this.renderer.removeClass(document.body, 'sidebar-hidden');
        } else {
            this.renderer.addClass(document.body, 'sidebar-hidden');
        }
    }

    // Toogle Class
    buttonStates: { [key: string]: boolean } = {
        connectedAppsMenuBtn: false,
        languageMenuButton: false,
        notificationsMenuBtn: false,
        profileMenuBtn: false,
        settingsMenuBtn: false
    };
    toggleClass(buttonId: string) {
        // Check if the clicked button is already active
        const isCurrentlyActive = this.buttonStates[buttonId];
        // Set all buttons to inactive
        for (const key in this.buttonStates) {
            this.buttonStates[key] = false;
        }
        // Toggle the clicked button based on its previous state
        this.buttonStates[buttonId] = !isCurrentlyActive;
    }

    // Fullscreen
    isFullscreen: boolean = false;
    ngAfterViewInit() {
        if (isPlatformBrowser(this.platformId)) {
            // Only add event listeners if the platform is the browser
            document.addEventListener('fullscreenchange', this.onFullscreenChange.bind(this));
            document.addEventListener('webkitfullscreenchange', this.onFullscreenChange.bind(this));
            document.addEventListener('mozfullscreenchange', this.onFullscreenChange.bind(this));
            document.addEventListener('MSFullscreenChange', this.onFullscreenChange.bind(this));
        }
    }
    toggleFullscreen() {
        if (this.isFullscreen) {
            this.closeFullscreen();
        } else {
            this.openFullscreen();
        }
    }
    openFullscreen() {
        if (isPlatformBrowser(this.platformId)) {
            const element = document.documentElement as HTMLElement & {
                mozRequestFullScreen?: () => Promise<void>;
                webkitRequestFullscreen?: () => Promise<void>;
                msRequestFullscreen?: () => Promise<void>;
            };
            if (element.requestFullscreen) {
                element.requestFullscreen();
            } else if (element.mozRequestFullScreen) { // Firefox
                element.mozRequestFullScreen();
            } else if (element.webkitRequestFullscreen) { // Chrome, Safari, and Opera
                element.webkitRequestFullscreen();
            } else if (element.msRequestFullscreen) { // IE/Edge
                element.msRequestFullscreen();
            }
        }
    }
    closeFullscreen() {
        if (isPlatformBrowser(this.platformId)) {
            const doc = document as Document & {
                mozCancelFullScreen?: () => Promise<void>;
                webkitExitFullscreen?: () => Promise<void>;
                msExitFullscreen?: () => Promise<void>;
            };
            if (document.exitFullscreen) {
                document.exitFullscreen();
            } else if (doc.mozCancelFullScreen) { // Firefox
                doc.mozCancelFullScreen();
            } else if (doc.webkitExitFullscreen) { // Chrome, Safari, and Opera
                doc.webkitExitFullscreen();
            } else if (doc.msExitFullscreen) { // IE/Edge
                doc.msExitFullscreen();
            }
        }
    }
    onFullscreenChange() {
        if (isPlatformBrowser(this.platformId)) {
            const doc = document as Document & {
                webkitFullscreenElement?: Element;
                mozFullScreenElement?: Element;
                msFullscreenElement?: Element;
            };
            this.isFullscreen = !!(document.fullscreenElement || doc.webkitFullscreenElement || doc.mozFullScreenElement || doc.msFullscreenElement);
        }
    }

    signOut(): void {
        this.authService.signOut().subscribe({
            next: () => this.router.navigate(['/authentication/logout']),
            error: () => this.router.navigate(['/authentication/logout'])
        });
    }

}