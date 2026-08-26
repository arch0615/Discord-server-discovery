import { NextResponse, type NextRequest } from "next/server";

/**
 * Route protection at the edge.
 *
 * This only checks whether a session cookie is *present*. It cannot check
 * whether the session is valid — the cookie is httpOnly and signed by the
 * backend, and validating it here would mean sharing the signing key with the
 * frontend. Its job is to avoid rendering the application shell for an
 * obviously signed-out visitor; AuthGuard performs the authoritative check
 * against the backend (use case UC-97).
 */
const SESSION_COOKIE = process.env.NEXT_PUBLIC_AUTH_COOKIE_NAME ?? "wfi_session";

/** Paths reachable without a session. */
const PUBLIC_PATHS = ["/login"];

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const hasSessionCookie = request.cookies.has(SESSION_COOKIE);
  const isPublic = PUBLIC_PATHS.some(
    (path) => pathname === path || pathname.startsWith(`${path}/`),
  );

  if (!hasSessionCookie && !isPublic) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    // Preserve where they were heading so sign-in can return them there.
    url.search = `?next=${encodeURIComponent(pathname + search)}`;
    return NextResponse.redirect(url);
  }

  if (hasSessionCookie && isPublic) {
    const url = request.nextUrl.clone();
    url.pathname = "/dashboard";
    url.search = "";
    return NextResponse.redirect(url);
  }

  return NextResponse.next();
}

export const config = {
  // Everything except Next.js internals, static assets, the favicon — and
  // /api, which is proxied to the backend.
  //
  // This middleware guards *pages*: it redirects a signed-out visitor to the
  // sign-in form. Applying that to an API call is wrong in a way that is hard
  // to debug from the client, because a fetch expecting JSON receives a 307 to
  // an HTML page instead of the 401 it knows how to handle. The API
  // authenticates every request itself and already answers 401 correctly.
  matcher: [
    "/((?!api|_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|webp)$).*)",
  ],
};
