"use client";

import { useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";
import { createClient } from "@/lib/supabase/client";

export function UserMenu({ email }: { email: string | null }) {
  const router = useRouter();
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
      {email ? (
        <span className="text-muted-foreground hidden max-w-[220px] truncate text-sm lg:inline">
          {email}
        </span>
      ) : null}
      <Button
        variant="ghost"
        size="icon"
        aria-label={messages.topbar.signOut}
        title={messages.topbar.signOut}
        disabled={pending}
        onClick={handleSignOut}
      >
        <LogOut className="h-5 w-5" aria-hidden="true" />
      </Button>
    </div>
  );
}
