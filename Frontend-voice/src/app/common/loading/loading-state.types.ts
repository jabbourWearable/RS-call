import { Subscription } from 'rxjs';

export type LoadingPhase =
    | 'idle'
    | 'loading'
    | 'still-working'
    | 'loaded'
    | 'error'
    | 'offline';

export interface TabLoadingError {
    kind: 'network' | 'server' | 'timeout' | 'offline';
    status: number;
    message: string;
}

export interface TabLoadingState {
    routeKey: string;
    phase: LoadingPhase;
    seq: number;
    startedAt: number | null;
    lastError: TabLoadingError | null;
}

export interface PendingRequest {
    routeKey: string;
    seq: number;
    kind: 'critical' | 'optional';
    startedAt: number;
    subscription: Subscription;
}

export const LOADING_REVEAL_THRESHOLD_MS = 200;
export const LOADING_STILL_WORKING_AT_MS = 10_000;
export const LOADING_TIMEOUT_AT_MS = 30_000;
export const LOADING_OFFLINE_REVEAL_MS = 2_000;
