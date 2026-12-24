import { NextResponse, type NextRequest } from "next/server";

/**
 * Sends visitors with no sign-in history to /login before an app screen loads.
 * This is routing, not security: the backend authorises every request.
 *
 * Kept in step with SESSION_HINT_COOKIE in lib/api/client.ts, which is not
 * imported here so that browser code stays out of the middleware bundle.
 */
const SESSION_HINT_COOKIE = "nirmaan_session";

export function middleware(request: NextRequest): NextResponse {
  if (request.cookies.has(SESSION_HINT_COOKIE)) return NextResponse.next();

  const { pathname, search } = request.nextUrl;
  // In a standalone server `nextUrl` carries the bind address, so redirecting
  // from it would send people to localhost. Use the host they asked for.
  const { headers } = request;
  const host = headers.get("x-forwarded-host") ?? headers.get("host") ?? request.nextUrl.host;
  const protocol =
    headers.get("x-forwarded-proto")?.split(",")[0]?.trim() ??
    request.nextUrl.protocol.replace(":", "");
  const login = new URL("/login", `${protocol}://${host}`);
  login.searchParams.set("next", `${pathname}${search}`);
  return NextResponse.redirect(login);
}

// Marketing and auth pages never pay for middleware.
export const config = { matcher: ["/field/:path*", "/cockpit/:path*"] };
