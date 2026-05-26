import { Component } from '@angular/core';
import { FileUploadModule } from '@iplab/ngx-file-upload';
import { DateInputLangDirective } from '../../common/date-input-lang.directive';

@Component({
    selector: 'app-account-settings',
    imports: [FileUploadModule, DateInputLangDirective],
    templateUrl: './account-settings.component.html',
    styleUrl: './account-settings.component.scss'
})
export class AccountSettingsComponent {

    // File Uploader
    public multiple: boolean = false;

}