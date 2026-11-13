import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { MobileNav } from "@/components/shell/mobile-nav";
import { Sidebar } from "@/components/shell/sidebar";
import { Topbar } from "@/components/shell/topbar";
import type { UsageInfo } from "@/components/shell/usage-meter";
import { getMe } from "@/lib/api-client";
import { createClient } from "@/lib/supabase/server";

/** Каркас закрытой части: сайдбар, верхняя панель, нижняя навигация на телефоне. */
export default async function AppLayout({ children }: Readonly<{ children: ReactNode }>) {
  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const claims = claimsData?.claims;
  if (!claims) {
    redirect("/login");
  }

  // Токен передаётся бэкенду, который сам проверяет подпись, срок, aud и iss.
  const {
    data: { session },
  } = await supabase.auth.getSession();
  const me = session ? await getMe(session.access_token) : null;

  const usage: UsageInfo | null =
    me && me.ok
      ? {
          plan: me.data.plan,
          minutesUsed: me.data.usage.minutes_used,
          minutesLimit: me.data.usage.minutes_limit,
        }
      : null;
  const email = typeof claims.email === "string" ? claims.email : null;

  return (
    <div className="flex min-h-screen">
      <Sidebar usage={usage} />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar email={email} />
        <main className="flex-1 p-4 pb-24 md:p-8">{children}</main>
      </div>
      <MobileNav />
    </div>
  );
}
