import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { LocaleSync } from "@/components/locale-sync";
import { MobileNav } from "@/components/shell/mobile-nav";
import { Sidebar } from "@/components/shell/sidebar";
import { Topbar } from "@/components/shell/topbar";
import { UserProvider } from "@/components/shell/user-context";
import { isOnboarded } from "@/lib/onboarding";
import { createClient } from "@/lib/supabase/server";

/** Каркас закрытой части: сайдбар, верхняя панель, нижняя навигация на телефоне. */
export default async function AppLayout({ children }: Readonly<{ children: ReactNode }>) {
  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const claims = claimsData?.claims;
  if (!claims) {
    redirect("/login");
  }
  // Согласие и три шага после регистрации — до первого входа в приложение.
  if (!isOnboarded(claims)) {
    redirect("/onboarding");
  }

  const userId = typeof claims.sub === "string" ? claims.sub : "";
  const email = typeof claims.email === "string" ? claims.email : null;

  return (
    <div className="flex min-h-screen">
      <Sidebar userId={userId} />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar userId={userId} email={email} />
        <main className="flex-1 p-4 pb-24 md:p-8">
          <UserProvider userId={userId}>{children}</UserProvider>
          <LocaleSync userId={userId} />
        </main>
      </div>
      <MobileNav />
    </div>
  );
}
