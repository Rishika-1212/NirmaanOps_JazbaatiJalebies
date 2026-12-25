import { NextResponse, type NextRequest } from "next/server";


const SESSION_HINT_COOKIE = "nirmaan_session";

export function middleware(request: NextRequest): NextResponse {
  if (request.cookies.has(SESSION_HINT_COOKIE)) return NextResponse.next();

  const { pathname, search } = request.nextUrl;
  const { headers } = request;
  const host = headers.get("x-forwarded-host") ?? headers.get("host") ?? request.nextUrl.host;
  const protocol =
    headers.get("x-forwarded-proto")?.split(",")[0]?.trim() ??
    request.nextUrl.protocol.replace(":", "");
  const login = new URL("/login", `${protocol}://${host}`);
  login.searchParams.set("next", `${pathname}${search}`);
  return NextResponse.redirect(login);
}

export const config = { matcher: ["/field/:path*", "/cockpit/:path*"] };
