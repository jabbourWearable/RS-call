import { Injectable } from '@angular/core';

interface CacheEntry<T> {
    value: T;
    expiresAt: number;
}

@Injectable({ providedIn: 'root' })
export class DataCacheService {

    private readonly store = new Map<string, CacheEntry<unknown>>();

    /** Return the cached value if it exists and has not expired; null otherwise. */
    get<T>(key: string, maxAgeMs: number): T | null {
        const entry = this.store.get(key) as CacheEntry<T> | undefined;
        if (!entry) { return null; }
        if (Date.now() > entry.expiresAt) {
            this.store.delete(key);
            return null;
        }
        return entry.value;
    }

    /** Write a value to the cache with a TTL expressed in milliseconds. */
    set<T>(key: string, value: T, maxAgeMs: number): void {
        this.store.set(key, { value, expiresAt: Date.now() + maxAgeMs });
    }

    /** Remove a single entry (e.g. after a mutation that should force a fresh fetch). */
    delete(key: string): void {
        this.store.delete(key);
    }

    /** Remove all entries — called on sign-out to prevent stale data leaking between sessions. */
    clear(): void {
        this.store.clear();
    }
}
