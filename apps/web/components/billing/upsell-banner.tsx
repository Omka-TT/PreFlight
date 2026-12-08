"use client";

import { useQuery } from "@tanstack/react-query";
import { Sparkles, X } from "lucide-react";
import { useEffect, useState } from "react";

import { PayLink } from "@/components/billing/pay-link";
import { getUpsell, markUpsell } from "@/lib/api-client";
import type { Upsell, UpsellAction } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";

export const UPSELL_QUERY_KEY = "upsell";

// Отметка «показана» уходит один раз на подсказку, даже если блок смонтирован дважды.
const marked = new Set<string>();

async function send(id: string, action: UpsellAction): Promise<void> {
  const token = await getBrowserAccessToken();
  if (token) await markUpsell(token, id, action);
}

export function upsellText(hint: Upsell): { title: string; text: string } {
  const text = getMessages().upsell;
  if (hint.kind === "score_improved") {
    return {
      title: formatMessage(text.score_improved.title, {
        delta: Math.round(hint.delta ?? 0),
      }),
      text: text.score_improved.text,
    };
  }
  return text[hint.kind];
}

/**
 * Подсказка о тарифе в момент ценности (первый отчёт, оценка выросла, осталась одна
 * бесплатная проверка). Каждая показывается один раз; при оплаченном доступе их нет.
 */
export function UpsellBanner() {
  const text = getMessages().upsell;
  const query = useQuery({
    queryKey: [UPSELL_QUERY_KEY],
    queryFn: async (): Promise<Upsell | null> => {
      const token = await getBrowserAccessToken();
      if (!token) return null;
      const result = await getUpsell(token);
      return result.ok ? (result.data.upsell ?? null) : null;
    },
    retry: false,
    refetchOnWindowFocus: false,
  });
  const [closed, setClosed] = useState<string | null>(null);
  const hint = query.data ?? null;

  useEffect(() => {
    if (hint && !marked.has(hint.id)) {
      marked.add(hint.id);
      void send(hint.id, "shown");
    }
  }, [hint]);

  if (!hint || closed === hint.id) return null;
  const { title, text: body } = upsellText(hint);
  return (
    <aside
      aria-label={text.label}
      className="surface surface-glow animate-rise-in relative flex flex-col gap-3 p-4 pr-11 sm:flex-row sm:items-center"
    >
      <Sparkles className="text-primary h-5 w-5 shrink-0" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{title}</p>
        <p className="text-muted-foreground mt-0.5 text-sm">{body}</p>
      </div>
      <PayLink
        className="shrink-0 self-start sm:self-auto"
        onClick={() => void send(hint.id, "clicked")}
      />
      <button
        type="button"
        aria-label={text.close}
        onClick={() => {
          setClosed(hint.id);
          void send(hint.id, "dismissed");
        }}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring rounded-control absolute top-3 right-3 p-1 transition-colors focus-visible:ring-2 focus-visible:outline-none"
      >
        <X className="h-4 w-4" aria-hidden="true" />
      </button>
    </aside>
  );
}
