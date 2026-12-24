# NirmaanOps frontend

```bash
npm ci
cp .env.example .env.local
npm run dev            # http://localhost:3000
```

| Command | Does |
| --- | --- |
| `npm run typecheck` | Strict TypeScript, including message keys |
| `npm run check:i18n` | Same keys and placeholders in all four languages, no forbidden wording |
| `npm run gen:api` | Writes `lib/api/schema.d.ts` from the backend's OpenAPI document |

## Docker

```bash
docker build --build-arg API_PROXY_ORIGIN=http://backend:8000 -t nirmaanops-frontend .
docker run -p 3000:3000 nirmaanops-frontend
```

`API_PROXY_ORIGIN` is fixed at build time. The build downloads fonts from Google.

## Backend contract to confirm

Everything assumed about the backend is in `lib/api/client.ts` (`API_PATHS`, wire schemas, input types).

| Request | Assumption |
| --- | --- |
| `GET /auth/providers` | `{ "google": boolean }` |
| `POST /auth/login` | `{ phone, pin }` or `{ phone, password }`, returns a session |
| `POST /auth/enrol` | `{ code, pin }`, returns a session |
| `POST /auth/refresh`, `/auth/logout` | HttpOnly refresh cookie; refresh returns a session |
| `GET /auth/google/start?redirect_to=/login?sso=1` | Sets the refresh cookie, then redirects back |
| `POST /onboarding` | With `owner { name, phone, pin }` it creates the account and returns a session. Without it, the caller is already signed in |

A session is `{ access_token, expires_in, user: { id, name, role, org_id, locale } }`. `org_id: null` sends the user to `/onboarding`.
Errors may carry `speak_key` and `speak_params` at the top level, or under `error` or `detail`. A key is looked up as `speak.<speak_key>` in `messages/*.json`.
After onboarding, choosing to import a sheet opens `/cockpit?setup=import`.

## Media

`public/media` holds stand-ins cropped from the design mockups. Replace the files under the same names.
