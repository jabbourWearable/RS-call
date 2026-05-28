import { Injectable } from '@angular/core';

interface CacheEntry<T> {
    value: T;
    storedAt: number;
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

    /**
     * Return the cached value and whether it is still within freshMs of being stored,
     * WITHOUT deleting the entry. Returns null only when the key is absent.
     * Used for stale-while-revalidate: a fresh:false result means render stale + refresh.
     */
    peek<T>(key: string, freshMs: number): { value: T; fresh: boolean } | null {
        const entry = this.store.get(key) as CacheEntry<T> | undefined;
        if (!entry) { return null; }
        return { value: entry.value, fresh: Date.now() - entry.storedAt < freshMs };
    }

    /** Write a value to the cache with a TTL expressed in milliseconds. */
    set<T>(key: string, value: T, maxAgeMs: number): void {
        const now = Date.now();
        this.store.set(key, { value, storedAt: now, expiresAt: now + maxAgeMs });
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
