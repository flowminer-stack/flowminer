import axios, { AxiosInstance } from 'axios';
import { describeApiError, rememberApiError } from '@/utils/apiError';

// ─── Axios Instance ──────────────────────────────────────────────────────────

const api: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  headers: { 'Content-Type': 'application/json' },
  timeout: 120000, // 2 minutes — mining operations can be slow
});

// Request interceptor: attach auth token
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('flowminer_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    // The instance defaults to JSON. With that header axios turns a FormData
    // body into JSON and drops any file in it, so for FormData we remove the
    // header and let the browser write multipart/form-data with its boundary.
    if (typeof FormData !== 'undefined' && config.data instanceof FormData) {
      config.headers.delete('Content-Type');
    }
    return config;
  },
  (error) => Promise.reject(error),
);

// The auth store registers this so a 401 ends the session through the store
// (state cleared, router sends the user to /login with their place saved)
// instead of a hard page load that forgets where they were.
let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

// Sign-in and demo-token calls answer 401 for bad credentials, which is not
// an expired session.
const SESSIONLESS_PATHS = [
  '/auth/login',
  '/auth/login/json',
  '/auth/demo',
  '/auth/activate',
  '/auth/reset-password',
  '/auth/verify-email',
];

// Response interceptor: a 401 means the token is no longer valid.
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      const url: string = error.config?.url ?? '';
      if (!SESSIONLESS_PATHS.some((p) => url.endsWith(p))) {
        if (unauthorizedHandler) {
          unauthorizedHandler();
        } else {
          localStorage.removeItem('flowminer_token');
          if (window.location.pathname !== '/login') {
            window.location.href = '/login';
          }
        }
      }
    }
    // Replace axios's "Request failed with status code 404" with a plain
    // sentence. Pages that show `err.message` then read well, and ErrorState
    // can look the raw details up by this sentence (U-025).
    if (error && typeof error === 'object' && 'isAxiosError' in error) {
      const info = describeApiError(error);
      rememberApiError(info);
      error.message = info.message;
    }
    return Promise.reject(error);
  },
);

export { api };
export default api;
