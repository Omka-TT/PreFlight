"use client";

import { dateFormat } from "@/lib/format";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, X } from "lucide-react";
import { useId, useState, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import { createShare, listShares, revokeShare } from "@/lib/api-client";
import type { CreatedShare, ShareList } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.share;
const DAYS = [1, 7, 30] as const;
const dateFormatter = dateFormat({ dateStyle: "medium", timeStyle: "short" });

async function token(): Promise<string> {
  const value = await getBrowserAccessToken();
  if (!value) throw new Error(messages.home.errors.sessionExpired);
  return value;
}

export function publicReportUrl(shareToken: string): string {
  return `${window.location.origin}/r/${encodeURIComponent(shareToken)}`;
}

/** Ссылка только для чтения: срок, отзыв, токен показывается один раз. */
export function ShareDialog({
  projectId,
  videoId,
  onClose,
}: {
  projectId: string;
  videoId: string;
  onClose: () => void;
}) {
  const titleId = useId();
  const queryClient = useQueryClient();
  const key = ["shares", projectId] as const;
  const [days, setDays] = useState<(typeof DAYS)[number]>(7);
  const [created, setCreated] = useState<CreatedShare | null>(null);
  const [copied, setCopied] = useState(false);
  const shares = useQuery({
    queryKey: key,
    queryFn: async (): Promise<ShareList> => {
      const result = await listShares(await token(), projectId);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });
  const create = useMutation({
    mutationFn: async () => {
      const result = await createShare(await token(), projectId, { days, video_id: videoId });
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
    onSuccess: (data) => {
      setCreated(data);
      setCopied(false);
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });
  const revoke = useMutation({
    mutationFn: async (shareId: string) => {
      const result = await revokeShare(await token(), projectId, shareId);
      if (!result.ok) throw new Error(result.message);
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: key }),
  });

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") onClose();
  }

  async function copy(url: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const url = created ? publicReportUrl(created.token) : null;
  return (
    <div
      className="animate-fade-in bg-overlay fixed inset-0 z-50 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
        onClick={(event) => event.stopPropagation()}
        className="surface animate-rise-in shadow-overlay w-full max-w-lg p-5"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id={titleId} className="text-lg font-semibold">
            {text.title}
          </h2>
          <Button variant="ghost" size="icon" aria-label={text.close} autoFocus onClick={onClose}>
            <X className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>
        <p className="text-muted-foreground mt-1 text-sm">{text.description}</p>
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <label className="text-sm">
            <span className="text-muted-foreground text-xs">{text.days}</span>
            <select
              value={days}
              onChange={(event) => setDays(Number(event.target.value) as (typeof DAYS)[number])}
              className="rounded-control border-input bg-background mt-1 block h-9 border px-2"
            >
              {DAYS.map((value) => (
                <option key={value} value={value}>
                  {text.daysOption[String(value) as "1" | "7" | "30"]}
                </option>
              ))}
            </select>
          </label>
          <Button disabled={create.isPending} onClick={() => create.mutate()}>
            {text.create}
          </Button>
        </div>
        {create.isError ? (
          <p role="alert" className="text-danger mt-2 text-xs">
            {text.error}: {create.error.message}
          </p>
        ) : null}
        {url ? (
          <div className="mt-4 space-y-2">
            <p className="text-warning text-xs">{text.created}</p>
            <div className="flex items-center gap-2">
              <input
                readOnly
                value={url}
                onFocus={(event) => event.target.select()}
                className="rounded-control border-input bg-background h-9 flex-1 border px-2 text-xs"
              />
              <Button size="sm" variant="secondary" onClick={() => void copy(url)}>
                <Copy className="h-4 w-4" aria-hidden="true" />
                {copied ? text.copied : text.copy}
              </Button>
            </div>
          </div>
        ) : null}
        {shares.data && shares.data.items.length > 0 ? (
          <div className="mt-5">
            <h3 className="text-muted-foreground text-xs font-medium">{text.list}</h3>
            <ul className="mt-2 space-y-2">
              {shares.data.items.map((item) => (
                <li key={item.id} className="flex items-center justify-between gap-3 text-xs">
                  <span>
                    {formatMessage(getMessages().versions.option, { number: item.version_number })}
                    {" · "}
                    {item.active
                      ? formatMessage(text.active, {
                          date: dateFormatter.format(new Date(item.expires_at)),
                          views: item.view_count,
                        })
                      : text.inactive}
                  </span>
                  {item.active ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="text-danger"
                      disabled={revoke.isPending}
                      onClick={() => revoke.mutate(item.id)}
                    >
                      {text.revoke}
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </div>
  );
}
