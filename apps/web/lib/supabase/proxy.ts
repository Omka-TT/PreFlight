import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { getSupabaseEnv } from "./env";

// /r/… — публичная страница отчёта по ссылке (только чтение, без входа); /legal — условия и
// политика (ссылки с формы регистрации).
const PUBLIC_PATHS = ["/login", "/auth", "/r", "/legal"];
// «/» — лендинг для гостей (вошедших ведёт в рабочее пространство).
const LANDING_PATH = "/";
const SIGNED_IN_HOME = "/home";

function isPublicPath(pathname: string): boolean {
  if (pathname === LANDING_PATH) return true;
  return PUBLIC_PATHS.some((path) => pathname === path || pathname.startsWith(`${path}/`));
}

/** Обновляет сессию Supabase и не пускает неавторизованных в закрытые разделы. */
export async function updateSession(request: NextRequest): Promise<NextResponse> {
  let supabaseResponse = NextResponse.next({ request });
  const { url, anonKey } = getSupabaseEnv();

  const supabase = createServerClient(url, anonKey, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet) {
        cookiesToSet.forEach(({ name, value }) => request.cookies.set(name, value));
        supabaseResponse = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) =>
          supabaseResponse.cookies.set(name, value, options),
        );
      },
    },
  });

  // Между созданием клиента и getClaims() не должно быть другого кода:
  // иначе пользователей может случайно разлогинивать.
  const { data } = await supabase.auth.getClaims();
  const isSignedIn = Boolean(data?.claims);
  const { pathname } = request.nextUrl;

  if (!isSignedIn && !isPublicPath(pathname)) {
    return redirectWithCookies(request, supabaseResponse, "/login");
  }
  if (isSignedIn && (pathname === "/login" || pathname === "/")) {
    return redirectWithCookies(request, supabaseResponse, SIGNED_IN_HOME);
  }
  return supabaseResponse;
}

/** Редирект, который сохраняет обновлённые cookies сессии. */
function redirectWithCookies(
  request: NextRequest,
  sessionResponse: NextResponse,
  pathname: string,
): NextResponse {
  const target = request.nextUrl.clone();
  target.pathname = pathname;
  target.search = "";
  const response = NextResponse.redirect(target);
  sessionResponse.cookies.getAll().forEach((cookie) => response.cookies.set(cookie));
  return response;
}
