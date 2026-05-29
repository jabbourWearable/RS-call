// Load test — ramps virtual users against the landing page to check it holds up
// under concurrent traffic. Thresholds gate the CI build.
// Run locally:  k6 run -e BASE_URL=http://localhost:4201 tests/k6/load.js
import http from 'k6/http';
import { check } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:4201';

export const options = {
  scenarios: {
    ramping_load: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '15s', target: 20 }, // ramp up to 20 concurrent users
        { duration: '30s', target: 20 }, // hold steady
        { duration: '10s', target: 0 },  // ramp down
      ],
      gracefulRampDown: '5s',
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],                 // <1% errors
    http_req_duration: ['p(95)<800', 'p(99)<1500'], // latency budget
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/`);
  check(res, { 'status is 200': (r) => r.status === 200 });
}
