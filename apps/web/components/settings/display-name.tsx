"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useState, type FormEvent } from "react";

import { useUserId } from "@/components/shell/user-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { updateDisplayName } from "@/lib/api-client";
import { getMessages } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.profile;
export const DISPLAY_NAME_MAX = 40;

/** «Как к тебе обращаться?» в настройках. Пустое поле — показывается почта. */
export function DisplayNameForm() {
  const userId = useUserId();
  const queryClient = useQueryClient();
  const me = useQuery(meQueryOptions(userId, browserMeDeps));
  // null — пользователь ещё не правил поле: показываем имя из профиля.
  const [draft, setDraft] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState<{ ok: boolean; message: string } | null>(null);
  const value = draft ?? me.data?.display_name ?? "";

  async function save(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setStatus(null);
    const token = await getBrowserAccessToken();
    const result = token
      ? await updateDisplayName(token, value.trim() || null)
      : { ok: false as const, status: null, message: messages.home.errors.sessionExpired };
    setPending(false);
    if (!result.ok) {
      setStatus({ ok: false, message: result.message });
      return;
    }
    setDraft(null);
    setStatus({ ok: true, message: text.saved });
    await queryClient.invalidateQueries({ queryKey: ["me"] });
  }

  return (
    <section className="surface animate-rise-in p-5 md:p-6">
      <h2 className="text-lg font-semibold">{text.nameTitle}</h2>
      <p className="text-muted-foreground mt-1 text-sm">{text.nameHint}</p>
      <form onSubmit={save} className="mt-4 flex flex-col gap-3 sm:flex-row">
        <label htmlFor="display-name" className="sr-only">
          {text.nameLabel}
        </label>
        <Input
          id="display-name"
          value={value}
          maxLength={DISPLAY_NAME_MAX}
          autoComplete="given-name"
          placeholder={text.namePlaceholder}
          disabled={me.isPending}
          onChange={(event) => setDraft(event.target.value)}
          className="sm:max-w-xs"
        />
        <Button type="submit" disabled={pending || me.isPending}>
          {pending ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
          {text.save}
        </Button>
      </form>
      {status ? (
        <p
          role={status.ok ? "status" : "alert"}
          className={status.ok ? "text-success mt-2 text-sm" : "text-danger mt-2 text-sm"}
        >
          {status.message}
        </p>
      ) : null}
    </section>
  );
}
