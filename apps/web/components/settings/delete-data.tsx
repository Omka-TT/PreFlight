"use client";

import { intlLocale } from "@/lib/format";
import { useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { deleteMyData } from "@/lib/api-client";
import { formatMessage, getMessages } from "@/lib/i18n";
import { clearAllDrafts } from "@/lib/form-draft";
import { createClient } from "@/lib/supabase/client";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.settings.deleteData;

/**
 * «Удалить все мои данные». Подтверждение — ввод слова, по желанию вместе с аккаунтом.
 * Что остаётся (счётчик бесплатных проверок по хешу почты, записи об оплатах без привязки),
 * написано прямо в окне.
 */
export function DeleteData() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [word, setWord] = useState("");
  const [withAccount, setWithAccount] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const confirmed = word.trim().toLocaleLowerCase(intlLocale()) === text.word;

  async function remove() {
    setPending(true);
    setError(null);
    const token = await getBrowserAccessToken();
    if (!token) {
      setPending(false);
      setError(messages.home.errors.sessionExpired);
      return;
    }
    const result = await deleteMyData(token, withAccount);
    if (!result.ok) {
      setPending(false);
      setError(result.message);
      return;
    }
    queryClient.clear();
    clearAllDrafts();
    if (result.data.account_deleted) {
      // Аккаунта больше нет: выходим и показываем вход.
      await createClient()
        .auth.signOut()
        .catch(() => undefined);
      router.replace("/login");
      router.refresh();
      return;
    }
    setPending(false);
    setOpen(false);
    setWord("");
    setDone(formatMessage(text.done, { projects: result.data.projects }));
  }

  return (
    <section className="surface animate-rise-in p-5 md:p-6">
      <h2 className="text-lg font-semibold">{text.title}</h2>
      <p className="text-muted-foreground mt-1 max-w-2xl text-sm">{text.description}</p>
      {done ? (
        <p role="status" className="text-success mt-3 text-sm font-medium">
          {done}
        </p>
      ) : null}
      {open ? (
        <div className="bg-muted rounded-control animate-rise-in mt-4 max-w-xl space-y-4 p-4">
          <ul className="list-disc space-y-1 pl-5 text-sm">
            <li>{text.removes}</li>
            <li>{text.keeps}</li>
          </ul>
          <label className="flex cursor-pointer items-start gap-2 text-sm">
            <input
              type="checkbox"
              checked={withAccount}
              onChange={(event) => setWithAccount(event.target.checked)}
              className="accent-danger mt-0.5 h-4 w-4 shrink-0 cursor-pointer"
            />
            {text.withAccount}
          </label>
          <label className="block text-sm">
            <span className="font-medium">{formatMessage(text.typeWord, { word: text.word })}</span>
            <Input
              className="mt-1.5"
              value={word}
              autoComplete="off"
              onChange={(event) => setWord(event.target.value)}
            />
          </label>
          {error ? (
            <p role="alert" className="text-danger text-sm">
              {error}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <Button variant="danger" disabled={!confirmed || pending} onClick={() => void remove()}>
              {pending ? (
                <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Trash2 className="h-4 w-4" aria-hidden="true" />
              )}
              {withAccount ? text.confirmWithAccount : text.confirm}
            </Button>
            <Button variant="ghost" disabled={pending} onClick={() => setOpen(false)}>
              {messages.common.cancel}
            </Button>
          </div>
        </div>
      ) : (
        <Button
          variant="danger"
          className="mt-4"
          onClick={() => {
            setDone(null);
            setOpen(true);
          }}
        >
          <Trash2 className="h-4 w-4" aria-hidden="true" />
          {text.open}
        </Button>
      )}
    </section>
  );
}
