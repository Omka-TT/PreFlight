"use client";

import { dateFormat } from "@/lib/format";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, X } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { createShare, listShares, revokeShare } from "@/lib/api-client";
import type { CreatedShare, ShareList } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { copyText } from "@/lib/clipboard";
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
  const [copyFailed, setCopyFailed] = useState(false);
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
    onSuccess: (_data, shareId) => {
      // Отозвали только что созданную ссылку — не показываем её больше для копирования.
      if (created?.id === shareId) setCreated(null);
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });

  async function copy(url: string) {
    const ok = await copyText(url);
    setCopied(ok);
    setCopyFailed(!ok);
  }

  const url = created ? publicReportUrl(created.token) : null;
  return (
    <Modal sheet onClose={onClose} labelledBy={titleId} className="max-w-lg p-5">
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
        <div className="text-sm">
          <span className="text-muted-foreground text-xs" aria-hidden="true">
            {text.days}
          </span>
          <Select
            aria-label={text.days}
            value={String(days) as "1" | "7" | "30"}
            onChange={(value) => setDays(Number(value) as (typeof DAYS)[number])}
            options={DAYS.map((value) => ({
              value: String(value) as "1" | "7" | "30",
              label: text.daysOption[String(value) as "1" | "7" | "30"],
            }))}
            className="mt-1 h-9 w-auto min-w-32"
          />
        </div>
        <Button loading={create.isPending} onClick={() => create.mutate()}>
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
              className="rounded-control border-input bg-background h-10 min-w-0 flex-1 border px-2 text-xs md:h-9"
            />
            <Button size="sm" variant="secondary" onClick={() => void copy(url)}>
              <Copy className="h-4 w-4" aria-hidden="true" />
              {copied ? text.copied : text.copy}
            </Button>
          </div>
          {copyFailed ? (
            <p role="alert" className="text-warning text-xs">
              {getMessages().common.copyFailed}
            </p>
          ) : null}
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
                    loading={revoke.isPending && revoke.variables === item.id}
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
    </Modal>
  );
}
