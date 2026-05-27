import { Component, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { TranslateModule } from '@ngx-translate/core';
import { ToastService } from './toast.service';

@Component({
    selector: 'app-toast',
    standalone: true,
    imports: [CommonModule, TranslateModule],
    template: `
        @if (toast.message()) {
            <div
                role="alert"
                aria-live="assertive"
                class="fixed bottom-[24px] ltr:right-[24px] rtl:left-[24px] z-[9999]
                       flex items-center gap-[10px] px-[16px] py-[12px] rounded-lg shadow-lg
                       bg-red-600 text-white text-sm font-medium max-w-[360px]"
            >
                <i class="material-symbols-outlined !text-[18px] flex-shrink-0">error</i>
                <span class="flex-1">{{ toast.message() | translate }}</span>
                <button
                    type="button"
                    (click)="toast.dismiss()"
                    class="flex-shrink-0 opacity-70 hover:opacity-100 transition-opacity"
                    aria-label="Dismiss"
                >
                    <i class="material-symbols-outlined !text-[16px]">close</i>
                </button>
            </div>
        }
    `,
})
export class ToastComponent {
    readonly toast = inject(ToastService);
}
