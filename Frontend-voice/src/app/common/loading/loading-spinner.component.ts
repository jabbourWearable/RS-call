import { Component, Input } from '@angular/core';
import { TranslateModule } from '@ngx-translate/core';

export type LoadingSpinnerSize = 'sm' | 'md' | 'lg';

@Component({
    selector: 'app-loading-spinner',
    standalone: true,
    imports: [TranslateModule],
    templateUrl: './loading-spinner.component.html',
    styleUrl: './loading-spinner.component.scss',
})
export class LoadingSpinnerComponent {
    @Input() label: string = 'LOADING.LOADING';
    @Input() size: LoadingSpinnerSize = 'md';
}
