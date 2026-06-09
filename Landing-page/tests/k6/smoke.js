// Smoke test — verifies the landing page is up and serving correctly.
// Tiny load (1 user, a few iterations). Fails the build if ANY check or request fails.
// Run locally:  k6 run -e BASE_URL=http://localhost:4201 tests/k6/smoke.js
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:4201';

export const options = {
  vus: 1,
  iterations: 5,
  thresholds: {
    http_req_failed: ['rate==0'],      // zero failed requests allowed
    http_req_duration: ['p(95)<1000'], // 95% of responses under 1s
    checks: ['rate==1'],               // every check must pass
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/`);

  check(res, {
    'status is 200': (r) => r.status === 200,
    'serves HTML': (r) => (r.headers['Content-Type'] || '').includes('text/html'),
    'renders Kolligent landing': (r) => r.body.includes('Kolligent'),
    'has nav + signup hooks': (r) => r.body.includes('class="nav"') && r.body.includes('data-signup'),
    'body is non-trivial': (r) => r.body.length > 500,
  });

  sleep(1);
}
