import { Injectable } from '@angular/core';

@Injectable({ providedIn: 'root' })
export class WhatsappLinkService {
    buildChatUrl(e164Number: string | null | undefined, message: string): string | null {
        if (!e164Number) {
            return null;
        }
        const hasPlus = e164Number.startsWith('+');
        const digits = e164Number.replace(/\D/g, '');
        if (!digits) {
            return null;
        }
        const number = hasPlus ? `+${digits}` : digits;
        return `https://wa.me/${number}?text=${encodeURIComponent(message)}`;
    }
}
