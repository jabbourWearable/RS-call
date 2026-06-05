import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

/** One key/value pair inside a `keyvalue` section. */
export interface AiSectionKeyValue {
    key: string;
    value: string;
}

/**
 * A single render-anything section of customizable AI output (feature 035).
 * The backend (app/services/ai_sections.py) guarantees a closed `type` set and
 * a content shape matching that type; this component renders whatever it gets.
 */
export interface AiSection {
    label: string;
    type: 'text' | 'list' | 'keyvalue';
    content: string | string[] | AiSectionKeyValue[];
}

/**
 * Generic renderer for the AI "sections" envelope. Lets each client decide what
 * the AI returns (summary): the owner writes a prompt that emits labeled
 * sections and this component renders them in order, by type. RTL-aware and
 * styled to match the existing summary block so the default output is unchanged.
 */
@Component({
    selector: 'app-ai-sections',
    standalone: true,
    imports: [CommonModule],
    templateUrl: './ai-sections.component.html',
})
export class AiSectionsComponent {
    @Input() sections: AiSection[] | null = null;

    /** Coerce content for a `text` section. */
    asText(content: AiSection['content']): string {
        return typeof content === 'string' ? content : '';
    }

    /** Coerce content for a `list` section (keeps only string items). */
    asList(content: AiSection['content']): string[] {
        return Array.isArray(content)
            ? content.filter((item): item is string => typeof item === 'string')
            : [];
    }

    /** Coerce content for a `keyvalue` section. */
    asPairs(content: AiSection['content']): AiSectionKeyValue[] {
        return Array.isArray(content)
            ? content.filter(
                  (item): item is AiSectionKeyValue =>
                      !!item && typeof item === 'object' && 'key' in item,
              )
            : [];
    }
}
