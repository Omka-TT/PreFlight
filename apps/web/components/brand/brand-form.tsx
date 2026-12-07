"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { useUserId } from "@/components/shell/user-context";
import { ErrorRetry } from "@/components/ui/error-retry";
import { Button } from "@/components/ui/button";
import { ChoiceChip } from "@/components/ui/choice-chip";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { getBrand, updateBrand } from "@/lib/api-client";
import type { BrandProfileInput } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { clearDraft, readDraft, writeDraft } from "@/lib/form-draft";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

type Niche = NonNullable<BrandProfileInput["niche"]>;
type Tone = NonNullable<BrandProfileInput["tone"]>;
type Goal = NonNullable<BrandProfileInput["goal"]>;
type BrandPlatform = NonNullable<BrandProfileInput["platforms"]>[number];

const NICHES: readonly Niche[] = [
  "education",
  "lifestyle",
  "business",
  "humor",
  "expert",
  "games",
  "beauty",
  "travel",
  "food",
  "sport",
  "other",
];
const TONES: readonly Tone[] = [
  "friendly",
  "provocative",
  "calm_expert",
  "energetic",
  "humorous",
  "other",
];
const GOALS: readonly Goal[] = ["followers", "sales", "reach", "other"];
const PLATFORMS: readonly BrandPlatform[] = ["tiktok", "instagram_reels", "youtube_shorts"];
export const BRAND_QUERY_KEY = "brand";
const LIMITS = { niche_details: 200, audience: 400, tone_details: 200 } as const;

const messages = getMessages();
const text = messages.brandPage;

const EMPTY: Required<BrandProfileInput> = {
  niche: null,
  niche_details: "",
  audience: "",
  tone: null,
  tone_details: "",
  goal: null,
  platforms: [],
};

type BrandValue = Required<BrandProfileInput>;

const oneOf = <T extends string>(items: readonly T[], value: unknown): T | null =>
  typeof value === "string" && (items as readonly string[]).includes(value) ? (value as T) : null;
const textOf = (value: unknown, max: number): string =>
  typeof value === "string" ? value.slice(0, max) : "";

/** Черновик из sessionStorage: только известные значения, иначе — нет черновика. */
export function parseBrandDraft(raw: unknown): BrandValue | null {
  if (raw === null || typeof raw !== "object") return null;
  const item = raw as Record<string, unknown>;
  return {
    niche: oneOf(NICHES, item.niche),
    niche_details: textOf(item.niche_details, LIMITS.niche_details),
    audience: textOf(item.audience, LIMITS.audience),
    tone: oneOf(TONES, item.tone),
    tone_details: textOf(item.tone_details, LIMITS.tone_details),
    goal: oneOf(GOALS, item.goal),
    platforms: Array.isArray(item.platforms)
      ? PLATFORMS.filter((platform) => (item.platforms as unknown[]).includes(platform))
      : [],
  };
}

/** Одинаковы ли два профиля (платформы — без учёта порядка). */
export function sameBrand(a: BrandValue, b: BrandValue): boolean {
  return (
    a.niche === b.niche &&
    a.niche_details === b.niche_details &&
    a.audience === b.audience &&
    a.tone === b.tone &&
    a.tone_details === b.tone_details &&
    a.goal === b.goal &&
    a.platforms.length === b.platforms.length &&
    a.platforms.every((platform) => b.platforms.includes(platform))
  );
}

const draftKey = (userId: string) => `brand:${userId}`;

/**
 * «Бренд»: профиль канала. Сохраняется целиком; учитывается в разборах и тренере.
 * Несохранённые правки — черновик вкладки (переживают смену языка и обновление страницы),
 * рядом с кнопкой видно, сохранено ли всё.
 */
export function BrandForm() {
  const userId = useUserId();
  const queryClient = useQueryClient();
  const brand = useQuery({
    queryKey: [BRAND_QUERY_KEY, userId],
    queryFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await getBrand(token);
      if (!result.ok) {
        throw new Error(result.message);
      }
      return result.data;
    },
  });
  // null — пользователь ещё не правил форму: показываем сохранённый профиль.
  const [draft, setDraft] = useState<BrandValue | null>(() =>
    readDraft(draftKey(userId), parseBrandDraft),
  );
  const [pending, setPending] = useState(false);
  // «Сохранено» — ключом словаря: после смены языка текст тоже переводится.
  const [status, setStatus] = useState<{ ok: true } | { ok: false; message: string } | null>(null);

  useEffect(() => {
    if (draft) writeDraft(draftKey(userId), draft);
    else clearDraft(draftKey(userId));
  }, [draft, userId]);

  if (brand.isPending) {
    return (
      <div className="surface space-y-4 p-5 md:p-6" aria-busy="true">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }
  if (brand.isError) {
    return (
      <ErrorRetry
        className="surface p-5"
        message={text.loadError}
        retrying={brand.isFetching}
        onRetry={() => void brand.refetch()}
      />
    );
  }

  const saved = brand.data;
  const stored: BrandValue = {
    niche: saved.niche ?? null,
    niche_details: saved.niche_details ?? "",
    audience: saved.audience ?? "",
    tone: saved.tone ?? null,
    tone_details: saved.tone_details ?? "",
    goal: saved.goal ?? null,
    platforms: saved.platforms ?? [],
  };
  const value: BrandValue = draft ?? stored;
  const dirty = draft !== null && !sameBrand(draft, stored);

  function change(patch: Partial<BrandProfileInput>) {
    setStatus(null);
    // От последнего черновика, а не от значения этой отрисовки: две быстрые правки подряд
    // (выбор и ввод до перерисовки) не затирают друг друга.
    setDraft((previous) => {
      const next = { ...EMPTY, ...(previous ?? stored), ...patch };
      // Вернули как было — черновика нет, форма снова «всё сохранено».
      return sameBrand(next, stored) ? null : next;
    });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setStatus(null);
    const token = await getBrowserAccessToken();
    const result = token
      ? await updateBrand(token, value)
      : { ok: false as const, status: null, message: messages.home.errors.sessionExpired };
    setPending(false);
    if (!result.ok) {
      setStatus({ ok: false, message: result.message });
      return;
    }
    queryClient.setQueryData([BRAND_QUERY_KEY, userId], result.data);
    setDraft(null);
    setStatus({ ok: true });
  }

  return (
    <form onSubmit={save} className="surface surface-glow animate-rise-in space-y-7 p-5 md:p-6">
      <Group title={text.nicheTitle} role="radiogroup">
        {NICHES.map((item) => (
          <ChoiceChip
            key={item}
            label={text.niches[item]}
            layoutGroup="brand-niche"
            selected={value.niche === item}
            onClick={() => change({ niche: value.niche === item ? null : item })}
          />
        ))}
      </Group>
      <Field
        id="brand-niche-details"
        label={text.nicheDetails}
        value={value.niche_details}
        max={LIMITS.niche_details}
        placeholder={text.nicheDetailsPlaceholder}
        onChange={(niche_details) => change({ niche_details })}
      />

      <div>
        <label htmlFor="brand-audience" className="text-base font-semibold">
          {text.audienceTitle}
        </label>
        <p className="text-muted-foreground mt-1 text-sm">{text.audienceHint}</p>
        <textarea
          id="brand-audience"
          value={value.audience}
          maxLength={LIMITS.audience}
          rows={3}
          placeholder={text.audiencePlaceholder}
          onChange={(event) => change({ audience: event.target.value })}
          className={cn(
            "rounded-control border-border bg-card text-card-foreground hover:border-input mt-3 w-full resize-y border px-4 py-3 text-sm transition-[border-color,box-shadow] duration-200",
            "placeholder:text-muted-foreground focus-visible:border-primary focus-visible:ring-primary/15 focus-visible:ring-4 focus-visible:outline-none",
          )}
        />
        <Counter count={value.audience.length} max={LIMITS.audience} />
      </div>

      <Group title={text.toneTitle} role="radiogroup">
        {TONES.map((item) => (
          <ChoiceChip
            key={item}
            label={text.tones[item]}
            layoutGroup="brand-tone"
            selected={value.tone === item}
            onClick={() => change({ tone: value.tone === item ? null : item })}
          />
        ))}
      </Group>
      <Field
        id="brand-tone-details"
        label={text.toneDetails}
        value={value.tone_details}
        max={LIMITS.tone_details}
        placeholder={text.toneDetailsPlaceholder}
        onChange={(tone_details) => change({ tone_details })}
      />

      <Group title={text.goalTitle} role="radiogroup">
        {GOALS.map((item) => (
          <ChoiceChip
            key={item}
            label={text.goals[item]}
            layoutGroup="brand-goal"
            selected={value.goal === item}
            onClick={() => change({ goal: value.goal === item ? null : item })}
          />
        ))}
      </Group>

      <Group title={text.platformsTitle} role="group">
        {PLATFORMS.map((item) => {
          const selected = value.platforms.includes(item);
          return (
            <ChoiceChip
              key={item}
              multiple
              label={messages.onboarding.platforms[item]}
              selected={selected}
              onClick={() =>
                change({
                  platforms: selected
                    ? value.platforms.filter((platform) => platform !== item)
                    : [...value.platforms, item],
                })
              }
            />
          );
        })}
      </Group>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <Button type="submit" loading={pending}>
          {text.save}
        </Button>
        <p
          data-testid="brand-save-state"
          aria-live="polite"
          className={cn("text-xs font-medium", dirty ? "text-warning" : "text-muted-foreground")}
        >
          {dirty ? text.unsaved : text.upToDate}
        </p>
      </div>
      <p className="text-muted-foreground -mt-4 text-xs">{text.usedBy}</p>
      {status ? (
        <p
          role={status.ok ? "status" : "alert"}
          className={status.ok ? "text-success text-sm" : "text-danger text-sm"}
        >
          {status.ok ? text.saved : status.message}
        </p>
      ) : null}
    </form>
  );
}

function Group({
  title,
  role,
  children,
}: {
  title: string;
  role: "radiogroup" | "group";
  children: ReactNode;
}) {
  return (
    <fieldset>
      <legend className="text-base font-semibold">{title}</legend>
      <div role={role} aria-label={title} className="mt-3 flex flex-wrap gap-2">
        {children}
      </div>
    </fieldset>
  );
}

function Field({
  id,
  label,
  value,
  max,
  placeholder,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  max: number;
  placeholder: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="-mt-3">
      <label htmlFor={id} className="text-muted-foreground text-sm">
        {label}
      </label>
      <Input
        id={id}
        value={value}
        maxLength={max}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1.5"
      />
    </div>
  );
}

function Counter({ count, max }: { count: number; max: number }) {
  return (
    <p className="text-muted-foreground mt-1 text-right text-xs" aria-live="polite">
      {formatMessage(text.counter, { count, max })}
    </p>
  );
}
