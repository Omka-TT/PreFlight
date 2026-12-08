"use client";

import { AnimatePresence } from "framer-motion";
import { dateFormat } from "@/lib/format";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Film, Link2, MoreHorizontal, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { VERDICT_TEXT } from "@/components/review/score-ring";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { deleteProject } from "@/lib/api-client";
import type { ProjectListItem } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { PROJECTS_QUERY_KEY } from "@/lib/projects-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.projects;
const dateFormatter = dateFormat({ dateStyle: "medium" });

type KnownStatus = Exclude<keyof typeof text.status, "unknown">;

function statusLabel(status: string): string {
  return status in text.status ? text.status[status as KnownStatus] : text.status.unknown;
}

/**
 * Карточка проекта: обложка (кадр ролика) или нейтральная подложка, балл кружком, название и
 * дата внизу, под ними кнопка «Открыть отчёт» — открывает только она; удаление — в меню «…».
 */
export function ProjectCard({ project }: { project: ProjectListItem }) {
  const title = project.title || messages.home.untitled;
  const checked = project.score !== null && project.score !== undefined;
  const cover = project.cover_url ?? null;
  const [broken, setBroken] = useState(false);
  // Кадр шире вертикального (16:9, 4:3, 1:1) вписывается целиком поверх размытой копии;
  // вертикальный заполняет карточку, как раньше.
  const [fitWhole, setFitWhole] = useState(false);
  const withImage = cover !== null && !broken;
  const SourceIcon = project.source_type === "youtube" ? Link2 : Film;
  const date = dateFormatter.format(new Date(project.checked_at ?? project.created_at));

  return (
    <article className="surface surface-glow group relative aspect-[3/4] overflow-hidden transition-transform duration-200 ease-out hover:-translate-y-0.5">
      {withImage ? (
        // Подписанная ссылка Supabase на час: next/image с оптимизацией здесь не нужен.
        <>
          {fitWhole ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={cover}
              alt=""
              aria-hidden="true"
              className="bg-video absolute inset-0 h-full w-full scale-110 object-cover opacity-60 blur-xl"
            />
          ) : null}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={cover}
            alt=""
            loading="lazy"
            onError={() => setBroken(true)}
            ref={(image) => {
              // Кадр из кеша браузера мог загрузиться до гидрации — onLoad тогда не придёт.
              if (image?.complete && image.naturalHeight > 0) {
                setFitWhole(image.naturalWidth / image.naturalHeight > 0.8);
              }
            }}
            onLoad={(event) => {
              const { naturalWidth, naturalHeight } = event.currentTarget;
              setFitWhole(naturalHeight > 0 && naturalWidth / naturalHeight > 0.8);
            }}
            className={cn(
              "absolute inset-0 h-full w-full transition-transform duration-200 group-hover:scale-[1.02]",
              fitWhole ? "object-contain" : "object-cover",
            )}
          />
        </>
      ) : (
        // Нет кадра: мягкий сине-индиго градиент вместо серой подложки.
        <div className="absolute inset-0 bg-[radial-gradient(120%_80%_at_30%_10%,color-mix(in_srgb,var(--cta-from)_35%,transparent),transparent_60%),radial-gradient(100%_70%_at_90%_80%,color-mix(in_srgb,var(--cta-to)_30%,transparent),transparent_60%)]">
          <SourceIcon
            className="text-primary/40 absolute top-1/3 left-1/2 h-9 w-9 -translate-x-1/2 -translate-y-1/2"
            aria-hidden="true"
          />
        </div>
      )}

      {withImage ? (
        // Затемнение под текстом: белый текст читается на любом кадре (tests/tokens.test.ts).
        <div
          aria-hidden="true"
          className="from-video/90 via-video/70 absolute inset-x-0 bottom-0 h-3/5 bg-linear-to-t via-50% to-transparent"
        />
      ) : null}

      {/* Справа — кнопка «…»: длинный статус обрезается, полный текст в подсказке. */}
      <div className="absolute top-3 right-15 left-3 flex">
        {checked ? (
          <ScoreBadge score={project.score ?? 0} verdict={project.verdict ?? null} />
        ) : (
          <span
            title={statusLabel(project.status)}
            className="bg-card/80 text-foreground shadow-card flex min-w-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium backdrop-blur-md"
          >
            <StatusDot status={project.status} />
            <span className="truncate">{statusLabel(project.status)}</span>
          </span>
        )}
      </div>

      <div className="absolute inset-x-0 bottom-0 p-3 sm:p-4">
        <h3
          title={title}
          className={cn(
            "line-clamp-2 text-sm leading-snug font-semibold",
            withImage ? "text-on-video" : "text-foreground",
          )}
        >
          {title}
        </h3>
        <p className={cn("mt-1 text-xs", withImage ? "text-on-video" : "text-muted-foreground")}>
          {project.mode === "clipping" ? `${text.modes.clipping} · ` : ""}
          {date}
        </p>
        {/* Открывает проект только эта кнопка (решение владельца 29.11.2026). */}
        <Link
          href={`/projects/${project.id}`}
          aria-label={formatMessage(text.open, { title })}
          className="group/open bg-card text-foreground shadow-card hover:shadow-raised hover:text-primary focus-visible:ring-ring mt-3 inline-flex h-10 items-center gap-1.5 rounded-full md:h-9 px-3.5 text-xs font-semibold transition-[transform,box-shadow,color] duration-200 ease-out hover:-translate-y-px focus-visible:ring-2 focus-visible:outline-none active:translate-y-0 active:scale-[0.97]"
        >
          {checked ? text.openReport : text.openProject}
          <ArrowRight
            className="h-3.5 w-3.5 transition-transform duration-200 ease-out group-hover/open:translate-x-0.5"
            aria-hidden="true"
          />
        </Link>
      </div>

      <CardMenu projectId={project.id} title={title} />
    </article>
  );
}

/** Точка статуса: пульсирует, пока проект ждёт или проходит проверку. */
function StatusDot({ status }: { status: string }) {
  const waiting = ["uploaded", "queued", "processing", "pending_download"].includes(status);
  const tone = status === "failed" ? "bg-danger" : status === "ready" ? "bg-success" : "bg-primary";
  return (
    <span className="relative flex h-2 w-2 shrink-0" aria-hidden="true">
      {waiting ? (
        <span className={cn("animate-ping-soft absolute inset-0 rounded-full", tone)} />
      ) : null}
      <span className={cn("relative h-2 w-2 rounded-full", tone)} />
    </span>
  );
}

function ScoreBadge({ score, verdict }: { score: number; verdict: ProjectListItem["verdict"] }) {
  return (
    <span
      className={cn(
        "bg-card shadow-card flex h-11 w-11 items-center justify-center rounded-full border-[3px] border-current text-sm font-semibold",
        verdict ? VERDICT_TEXT[verdict] : "text-foreground",
      )}
      aria-label={formatMessage(text.scoreLabel, { score })}
    >
      <span className="text-foreground">{score}</span>
    </span>
  );
}

function CardMenu({ projectId, title }: { projectId: string; title: string }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  const removal = useMutation({
    mutationFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const result = await deleteProject(token, projectId);
      if (!result.ok) throw new Error(result.message);
    },
    onSuccess: () => {
      setConfirming(false);
      void queryClient.invalidateQueries({ queryKey: [PROJECTS_QUERY_KEY] });
    },
  });

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (event instanceof MouseEvent && menuRef.current?.contains(event.target as Node)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <div ref={menuRef} className="absolute top-3 right-3 z-10">
      <button
        type="button"
        aria-label={formatMessage(text.menuLabel, { title })}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="bg-card text-foreground shadow-card hover:bg-muted focus-visible:ring-ring flex h-10 w-10 cursor-pointer items-center justify-center rounded-full md:h-9 md:w-9 transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
      >
        <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
      </button>
      {open ? (
        <div
          role="menu"
          className="bg-card/90 shadow-overlay rounded-control animate-scale-in backdrop-blur-md absolute top-full right-0 origin-top-right mt-1 min-w-40 p-1"
        >
          <button
            type="button"
            role="menuitem"
            autoFocus
            onClick={() => {
              setOpen(false);
              removal.reset();
              setConfirming(true);
            }}
            className="text-danger hover:bg-muted focus-visible:bg-muted flex w-full cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-sm focus-visible:outline-none"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            {text.deleteMenu}
          </button>
        </div>
      ) : null}
      <AnimatePresence>
        {confirming ? (
          <ConfirmDialog
            title={formatMessage(text.deleteTitle, { title })}
            description={removal.isError ? text.deleteError : text.deleteConfirm}
            confirmLabel={messages.common.delete}
            confirmLoading={removal.isPending}
            onCancel={() => setConfirming(false)}
            onConfirm={() => removal.mutate()}
          />
        ) : null}
      </AnimatePresence>
    </div>
  );
}
