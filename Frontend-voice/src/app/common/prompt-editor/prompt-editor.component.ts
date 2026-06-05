import {
    Component,
    EventEmitter,
    Input,
    OnChanges,
    Output,
    SimpleChanges,
    inject,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TranslateModule, TranslateService } from '@ngx-translate/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { DestroyRef } from '@angular/core';

import { CampaignService } from '../../services/campaigns/campaign.service';
import { PromptType, PromptTestResponse } from '../../services/campaigns/campaign.models';
import { AiSection, AiSectionsComponent } from '../ai-sections/ai-sections.component';

/**
 * Reusable owner-facing prompt editor + inline test studio (feature 035).
 *
 * Encapsulates the lock/unlock → edit → validate → save/revert flow plus the
 * stateless "test this prompt" panel, and renders summary output generically via
 * <app-ai-sections>. The parent owns persistence: it listens to (save)/(revert)
 * and, on success, pushes a fresh `value`/`hasOverride` back in (which re-locks
 * the editor). Used by the org-level default prompts on the settings page; the
 * stateless test endpoint is shared with the campaign studio.
 */
@Component({
    selector: 'app-prompt-editor',
    standalone: true,
    imports: [CommonModule, FormsModule, TranslateModule, AiSectionsComponent],
    templateUrl: './prompt-editor.component.html',
})
export class PromptEditorComponent implements OnChanges {
    /** 'summary' | 'briefing' — drives the test endpoint routing + output shape. */
    @Input() promptType: PromptType = 'summary';
    /** i18n keys for the section label, helper text and sample placeholder. */
    @Input() labelKey = '';
    @Input() helperKey = '';
    @Input() samplePlaceholderKey = '';
    /** The effective prompt text to show (org override if set, else system default). */
    @Input() value = '';
    /** True when an org-level override is set (drives the CUSTOM/DEFAULT badge). */
    @Input() hasOverride = false;
    /** Parent-controlled save-in-flight flag. */
    @Input() saving = false;

    /** Emits the trimmed prompt text the owner wants saved. */
    @Output() save = new EventEmitter<string>();
    /** Emits when the owner wants to clear the override (revert to default). */
    @Output() revert = new EventEmitter<void>();

    locked = true;
    editValue = '';
    errorKey = '';

    // ─── Inline test studio ───────────────────────────────────────────────────
    testOpen = false;
    testSample = '';
    testPending = false;
    testErrorKey = '';
    testLatest: PromptTestResponse | null = null;
    testPrevious: PromptTestResponse | null = null;

    private readonly campaignService = inject(CampaignService);
    private readonly translate = inject(TranslateService);
    private readonly destroyRef = inject(DestroyRef);

    ngOnChanges(changes: SimpleChanges): void {
        // When the parent pushes a new value (initial load, or after a save/revert
        // that changed the text), re-sync the textarea and re-lock.
        if (changes['value']) {
            this.editValue = this.value ?? '';
            this.locked = true;
            this.errorKey = '';
        }
        // Re-lock once the parent's save/revert settles (covers the case where the
        // saved text equals the previous value, so `value` did not change).
        if (changes['saving'] && changes['saving'].previousValue === true && !this.saving) {
            this.locked = true;
        }
    }

    unlock(): void {
        this.locked = false;
        this.errorKey = '';
    }

    cancel(): void {
        this.editValue = this.value ?? '';
        this.locked = true;
        this.errorKey = '';
    }

    onSave(): void {
        const trimmed = (this.editValue ?? '').trim();
        if (!trimmed) { this.errorKey = 'CAMPAIGN_SETTINGS.ERROR_EMPTY'; return; }
        if (trimmed.length < 20) { this.errorKey = 'CAMPAIGN_SETTINGS.ERROR_TOO_SHORT'; return; }
        if (trimmed.length > 4000) { this.errorKey = 'CAMPAIGN_SETTINGS.ERROR_TOO_LONG'; return; }
        this.errorKey = '';
        this.save.emit(trimmed);
    }

    onRevert(): void {
        if (!confirm(this.translate.instant('CAMPAIGN_SETTINGS.CONFIRM_REVERT'))) { return; }
        this.revert.emit();
    }

    toggleTest(): void { this.testOpen = !this.testOpen; }

    runTest(): void {
        const sample = (this.testSample ?? '').trim();
        const promptText = (this.editValue ?? '').trim();
        if (!sample || !promptText) { return; }

        this.testPending = true;
        this.testErrorKey = '';
        this.campaignService
            .testPrompt({ prompt_type: this.promptType, prompt_text: promptText, sample_input: sample })
            .pipe(takeUntilDestroyed(this.destroyRef))
            .subscribe({
                next: (res) => {
                    this.testPrevious = this.testLatest;
                    this.testLatest = res;
                    this.testPending = false;
                    if (res.status === 'error') { this.testErrorKey = 'CAMPAIGN_SETTINGS.TEST_ERROR'; }
                },
                error: () => {
                    this.testPending = false;
                    this.testErrorKey = 'CAMPAIGN_SETTINGS.TEST_ERROR';
                },
            });
    }

    /** Generic sections of a result (new envelope), or null. */
    sectionsOf(res: PromptTestResponse | null): AiSection[] | null {
        return res?.sections ?? null;
    }

    /** Free-text / legacy-JSON fallback for a result. */
    formatTestText(res: PromptTestResponse | null): string {
        if (!res || res.status === 'error') { return ''; }
        if (res.sections && res.sections.length > 0) { return ''; }
        if (res.output_text) { return res.output_text; }
        if (res.summary_sections) { return JSON.stringify(res.summary_sections, null, 2); }
        return '';
    }
}
