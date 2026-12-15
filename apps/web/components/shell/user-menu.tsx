"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { PlanBadge, shownName } from "@/components/shell/plan-badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { getMessages } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";
import { clearAllDrafts } from "@/lib/form-draft";
import { createClient } from "@/lib/supabase/client";

/** Имя (или почта, пока имени нет), статус Free/Pro и выход. */
export function UserMenu({ userId, email }: { userId: string; email: string | null }) {
  const router = useRouter();
  const me = useQuery(meQueryOptions(userId, browserMeDeps));
  const name = me.data ? shownName(me.data) : email;
  const queryClient = useQueryClient();
  const messages = getMessages();
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);

  async function handleSignOut() {
    setPending(true);
    setFailed(false);
    const { error } = await createClient().auth.signOut();
    if (error) {
      setFailed(true);
      setPending(false);
      return;
    }
    queryClient.clear();
    clearAllDrafts();
    router.replace("/login");
    router.refresh();
  }

  return (
    <div className="flex items-center gap-2">
      {failed ? (
        <span role="alert" className="text-danger text-xs">
          {messages.topbar.signOutError}
        </span>
      ) : null}
      {name ? (
        <span className="text-foreground hidden max-w-[220px] truncate text-sm font-medium sm:inline">
          {name}
        </span>
      ) : null}
      {me.data ? <PlanBadge pro={me.data.checks.paid_active} plan={me.data.plan} /> : null}
      <Button
        variant="ghost"
        size="icon"
        aria-label={messages.topbar.signOut}
        title={messages.topbar.signOut}
        disabled={pending}
        onClick={handleSignOut}
      >
        {pending ? (
          <Spinner className="h-5 w-5" />
        ) : (
          <LogOut className="h-5 w-5" aria-hidden="true" />
        )}
      </Button>
    </div>
  );
}
