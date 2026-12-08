import { type NextRequest } from "next/server";

import { redirectToPath } from "@/lib/redirect-path";
import { safeNext } from "@/lib/safe-next";
import { createClient } from "@/lib/supabase/server";

/**
 * Завершает вход по ссылке (письмо, Google, сброс пароля): меняет код на сессию и ведёт на
 * next (по умолчанию /home; онбординг закрытая часть откроет сама).
 */
export async function GET(request: NextRequest) {
  const code = request.nextUrl.searchParams.get("code");
  const next = safeNext(request.nextUrl.searchParams.get("next"));

  if (code) {
    const supabase = await createClient();
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (!error) {
      return redirectToPath(next);
    }
  }
  return redirectToPath("/login?error=callback");
}
