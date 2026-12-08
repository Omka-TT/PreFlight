"use client";

import { ErrorRetry } from "@/components/ui/error-retry";
import { useQuery } from "@tanstack/react-query";
import { Target } from "lucide-react";

import { PaywallMessage } from "@/components/billing/pay-link";
import { getAccuracy } from "@/lib/api-client";
import type { Accuracy } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { ApiQueryError } from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.accuracy;

/** Личная точность: только статистика автора; при малом числе видео — без чисел совпадений. */
export function AccuracyCard() {
  const accuracy = useQuery({
    queryKey: ["accuracy"],
    retry: (count, error) => !(error instanceof ApiQueryError && error.status === 402) && count < 2,
    queryFn: async (): Promise<Accuracy> => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const result = await getAccuracy(token);
      if (!result.ok) throw new ApiQueryError(result.message, result.status);
      return result.data;
    },
  });

  return (
    <section className="surface p-5">
      <h2 className="flex items-center gap-2 font-semibold">
        <Target className="text-primary h-5 w-5" aria-hidden="true" />
        {text.title}
      </h2>
      {accuracy.isPending ? (
        <p className="text-muted-foreground mt-2 text-sm">{text.loading}</p>
      ) : accuracy.isError ? (
        accuracy.error instanceof ApiQueryError && accuracy.error.status === 402 ? (
          <PaywallMessage className="mt-2" message={accuracy.error.message} status={402} />
        ) : (
          <ErrorRetry
            className="mt-2"
            message={text.loadError}
            retrying={accuracy.isFetching}
            onRetry={() => void accuracy.refetch()}
          />
        )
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
