import { redirect } from "next/navigation";

import { isOnboarded } from "@/lib/onboarding";
import { createClient } from "@/lib/supabase/server";

import { OnboardingFlow } from "./onboarding-flow";
import { Logo } from "@/components/logo";

/** Три шага после регистрации; пройденный онбординг не показывается второй раз. */
export default async function OnboardingPage() {
  const supabase = await createClient();
  const { data } = await supabase.auth.getClaims();
  const claims = data?.claims;
  if (!claims) redirect("/login");
  if (isOnboarded(claims)) redirect("/home");

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 p-4">
      <Logo />
      <OnboardingFlow />
    </main>
  );
}
