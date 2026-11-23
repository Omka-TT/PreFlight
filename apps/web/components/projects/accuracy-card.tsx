"use client";

import { useQuery } from "@tanstack/react-query";
import { Target } from "lucide-react";

import { getAccuracy } from "@/lib/api-client";
import type { Accuracy } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.accuracy;

/** Личная точность: только статистика автора; при малом числе видео — без чисел совпадений. */
export function AccuracyCard() {
  const accuracy = useQuery({
    queryKey: ["accuracy"],
    queryFn: async (): Promise<Accuracy> => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const result = await getAccuracy(token);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });

  return (
    <section className="rounded-card border-border bg-card border p-5">
      <h2 className="flex items-center gap-2 font-semibold">
        <Target className="text-primary h-5 w-5" aria-hidden="true" />
        {text.title}
      </h2>
      {accuracy.isPending ? (
        <p className="text-muted-foreground mt-2 text-sm">{text.loading}</p>
      ) : accuracy.isError ? (
        <p role="alert" className="text-danger mt-2 text-sm">
          {text.loadError}
        </p>
      ) : (
        <div className="mt-2 space-y-1">
          <p className="text-sm">{accuracy.data.summary}</p>
          {accuracy.data.by_platform.length > 0 ? (
            <p className="text-muted-foreground text-xs">
              {accuracy.data.by_platform
                .map((item) =>
                  item.matches === null || item.matches === undefined
                    ? formatMessage(text.platformRowFew, {
                        platform: messages.results.platforms[item.platform],
                        videos: item.videos,
                      })
                    : formatMessage(text.platformRow, {
                        platform: messages.results.platforms[item.platform],
                        matches: item.matches,
                        videos: item.videos,
                      }),
                )
                .join(" · ")}
            </p>
          ) : null}
          {accuracy.data.enough_data ? (
            <p className="text-muted-foreground text-xs">{accuracy.data.baseline_note}</p>
          ) : null}
          <p className="text-muted-foreground text-xs">{accuracy.data.method_note}</p>
        </div>
      )}
    </section>
  );
}
