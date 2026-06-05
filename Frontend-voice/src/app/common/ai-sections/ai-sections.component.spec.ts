import { ComponentFixture, TestBed } from '@angular/core/testing';

import { AiSection, AiSectionsComponent } from './ai-sections.component';

describe('AiSectionsComponent', () => {
    let fixture: ComponentFixture<AiSectionsComponent>;
    let component: AiSectionsComponent;

    beforeEach(async () => {
        await TestBed.configureTestingModule({
            imports: [AiSectionsComponent],
        }).compileComponents();

        fixture = TestBed.createComponent(AiSectionsComponent);
        component = fixture.componentInstance;
    });

    function render(sections: AiSection[] | null): HTMLElement {
        component.sections = sections;
        fixture.detectChanges();
        return fixture.nativeElement as HTMLElement;
    }

    it('renders a text section as a paragraph', () => {
        const el = render([{ label: 'מטרה', type: 'text', content: 'לתאם פגישה' }]);
        expect(el.textContent).toContain('מטרה');
        expect(el.querySelector('p')?.textContent).toContain('לתאם פגישה');
    });

    it('renders a list section as <li> items', () => {
        const el = render([{ label: 'צעדים', type: 'list', content: ['א', 'ב', 'ג'] }]);
        expect(el.querySelectorAll('li').length).toBe(3);
    });

    it('renders a keyvalue section as key: value rows', () => {
        const el = render([{
            label: 'לוגיסטיקה', type: 'keyvalue',
            content: [{ key: 'זמן', value: 'מחר' }, { key: 'מיקום', value: 'הנכס' }],
        }]);
        expect(el.textContent).toContain('זמן');
        expect(el.textContent).toContain('מחר');
        expect(el.textContent).toContain('מיקום');
    });

    it('renders nothing for null / empty sections', () => {
        expect(render(null).textContent?.trim()).toBe('');
        expect(render([]).textContent?.trim()).toBe('');
    });

    it('renders each label in order', () => {
        const el = render([
            { label: 'A', type: 'text', content: '1' },
            { label: 'B', type: 'list', content: ['2'] },
        ]);
        const labels = Array.from(el.querySelectorAll('p.font-semibold')).map(p => p.textContent?.trim());
        expect(labels).toEqual(['A', 'B']);
    });

    // ─── coercion helpers ─────────────────────────────────────────────────────
    it('asText returns string content, else empty', () => {
        expect(component.asText('hi')).toBe('hi');
        expect(component.asText(['x'])).toBe('');
    });

    it('asList keeps only string items', () => {
        expect(component.asList(['a', 'b'])).toEqual(['a', 'b']);
        expect(component.asList('nope')).toEqual([]);
    });

    it('asPairs keeps only {key,value} objects', () => {
        expect(component.asPairs([{ key: 'k', value: 'v' }])).toEqual([{ key: 'k', value: 'v' }]);
        expect(component.asPairs(['a'])).toEqual([]);
    });
});
