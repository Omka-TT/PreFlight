"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Trash2 } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ErrorRetry } from "@/components/ui/error-retry";
import { PageSpinner } from "@/components/ui/spinner";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Select } from "@/components/ui/select";
import { deleteResult, listResults, saveResult } from "@/lib/api-client";
import type { Platform, ResultItem, ResultList } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatViews } from "@/lib/review-query";
import { scrollBehavior } from "@/lib/motion";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.results;
const PLATFORMS: readonly Platform[] = ["tiktok", "youtube_shorts", "instagram_reels"];

export const RESULTS_QUERY_KEY = "results";

async function token(): Promise<string> {
  const value = await getBrowserAccessToken();
  if (!value) throw new Error(messages.home.errors.sessionExpired);
  return value;
}

function parseViews(value: string): number | null {
  const digits = value.replace(/[\s ]/g, "");
  if (!digits) return null;
  const number = Number(digits);
  return Number.isInteger(number) && number >= 0 ? number : null;
}

/** Просмотры после публикации выбранной версии: одна запись на платформу. */
export function ResultsPanel({ projectId, videoId }: { projectId: string; videoId: string }) {
  // Пришли по ссылке «Записать результат» (календарь): блок раскрыт и прокручен к себе.
  // Открытость — состояние React: при перерисовке атрибут open не сбрасывается.
  const detailsRef = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (window.location.hash !== "#results") return;
    // Раскрыть и прокрутить — после первой отрисовки страницы.
    const timer = window.setTimeout(() => {
      setOpen(true);
      window.setTimeout(
        () => detailsRef.current?.scrollIntoView({ behavior: scrollBehavior(), block: "start" }),
        0,
      );
    }, 50);
    return () => window.clearTimeout(timer);
  }, []);
  const queryClient = useQueryClient();
  const key = [RESULTS_QUERY_KEY, projectId] as const;
  const results = useQuery({
    queryKey: key,
    queryFn: async (): Promise<ResultList> => {
      const result = await listResults(await token(), projectId);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });
  const fieldId = useId();
  const [platform, setPlatform] = useState<Platform>("tiktok");
  const [views48, setViews48] = useState("");
  const [views7, setViews7] = useState("");
  const [publishedAt, setPublishedAt] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: async () => {
      const result = await saveResult(await token(), projectId, {
        platform,
        video_id: videoId,
        views_48h: parseViews(views48),
        views_7d: parseViews(views7),
        published_at: publishedAt ? new Date(`${publishedAt}T12:00:00`).toISOString() : null,
      });
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: key });
      void queryClient.invalidateQueries({ queryKey: ["accuracy"] });
    },
  });
  const remove = useMutation({
    mutationFn: async (id: string) => {
      const result = await deleteResult(await token(), projectId, id);
      if (!result.ok) throw new Error(result.message);
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: key }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (parseViews(views48) === null && parseViews(views7) === null) {
      setFormError(text.needViews);
      return;
    }
    setFormError(null);
    save.mutate();
  }

  const mine: ResultItem[] = (results.data?.items ?? []).filter(
    (item) => item.video_id === videoId,
  );

  return (
    <details
      ref={detailsRef}
      id="results"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      className="surface group"
    >
      <summary className="rounded-card focus-visible:ring-ring flex cursor-pointer list-none items-center justify-between gap-3 p-5 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset md:px-6">
        <span>
          <span className="block font-semibold">{text.title}</span>
          <span className="text-muted-foreground block text-sm">{text.description}</span>
        </span>
        <ChevronDown
          className="text-muted-foreground h-5 w-5 shrink-0 transition-transform duration-150 group-open:rotate-180"
          aria-hidden="true"
        />
      </summary>
      <div className="animate-rise-in px-5 pb-5 md:px-6">
        {results.isError ? (
          <ErrorRetry
            className="mt-2"
            message={text.loadError}
            retrying={results.isFetching}
            onRetry={() => void results.refetch()}
          />
        ) : results.isPending ? (
          <PageSpinner className="min-h-16" />
        ) : mine.length === 0 ? (
          <p className="text-muted-foreground mt-3 text-sm">{text.empty}</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {mine.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 text-sm">
                <span>
                  {formatMessage(text.row, {
                    platform: text.platforms[item.platform],
                    views48h: formatViews(item.views_48h) ?? text.dash,
                    views7d: formatViews(item.views_7d) ?? text.dash,
                  })}
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={text.delete}
                  title={text.delete}
                  disabled={remove.isPending}
                  loading={remove.isPending && remove.variables === item.id}
                  onClick={() => remove.mutate(item.id)}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={submit} className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="text-sm">
            <label htmlFor={`${fieldId}-platform`} className="text-muted-foreground text-xs">
              {text.platform}
            </label>
            <Select
              id={`${fieldId}-platform`}
              value={platform}
              onChange={setPlatform}
              options={PLATFORMS.map((item) => ({ value: item, label: text.platforms[item] }))}
              className="mt-1 h-10"
            />
          </div>
          <NumberField label={text.views48h} value={views48} onChange={setViews48} />
          <NumberField label={text.views7d} value={views7} onChange={setViews7} />
          <div className="text-sm">
            <label htmlFor={`${fieldId}-published`} className="text-muted-foreground text-xs">
              {text.publishedAt}
            </label>
            <DatePicker
              id={`${fieldId}-published`}
              value={publishedAt}
              onChange={setPublishedAt}
              clearable
              className="mt-1 h-10"
            />
          </div>
          <div className="flex items-center gap-3 sm:col-span-2 lg:col-span-4">
            <Button type="submit" size="sm" loading={save.isPending}>
              {text.save}
            </Button>
            {save.isSuccess ? <span className="text-success text-xs">{text.saved}</span> : null}
            {formError || save.isError ? (
              <span role="alert" className="text-danger text-xs">
                {formError ?? save.error?.message}
              </span>
            ) : null}
          </div>
        </form>
      </div>
    </details>
  );
}

function NumberField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="text-sm">
      <span className="text-muted-foreground text-xs">{label}</span>
      <input
        inputMode="numeric"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-control border-input bg-background mt-1 h-10 w-full border px-2 md:h-9"
      />
    </label>
  );
}
