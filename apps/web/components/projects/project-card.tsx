"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Film, Link2, MoreHorizontal, Trash2 } from "lucide-react";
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
const dateFormatter = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium" });

type KnownStatus = Exclude<keyof typeof text.status, "unknown">;

function statusLabel(status: string): string {
  return status in text.status ? text.status[status as KnownStatus] : text.status.unknown;
}

/**
 * Карточка проекта: обложка (кадр ролика) или нейтральная подложка, балл кружком, название и
 * дата внизу. Вся карточка — ссылка; удаление — в меню «…».
 */
export function ProjectCard({ project }: { project: ProjectListItem }) {
  const title = project.title || messages.home.untitled;
  const checked = project.score !== null && project.score !== undefined;
  const cover = project.cover_url ?? null;
  const [broken, setBroken] = useState(false);
  const withImage = cover !== null && !broken;
  const SourceIcon = project.source_type === "youtube" ? Link2 : Film;
  const date = dateFormatter.format(new Date(project.checked_at ?? project.created_at));

  return (
    <article className="surface group hover:shadow-raised relative aspect-[3/4] overflow-hidden transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-1 active:translate-y-0 active:duration-100">
      {withImage ? (
        // Подписанная ссылка Supabase на час: next/image с оптимизацией здесь не нужен.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={cover}
          alt=""
          loading="lazy"
          onError={() => setBroken(true)}
          className="absolute inset-0 h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.02]"
        />
      ) : (
        <div className="bg-muted text-muted-foreground absolute inset-0 flex items-center justify-center pb-16">
          <SourceIcon className="h-10 w-10" aria-hidden="true" />
        </div>
      )}

      {withImage ? (
        // Затемнение под текстом: белый текст читается на любом кадре (tests/tokens.test.ts).
        <div
          aria-hidden="true"
          className="from-video/90 via-video/70 absolute inset-x-0 bottom-0 h-1/2 bg-linear-to-t via-50% to-transparent"
        />
      ) : null}

      {/* Справа — кнопка «…»: длинный статус обрезается, полный текст в подсказке. */}
      <div className="absolute top-3 right-15 left-3 flex">
        {checked ? (
          <ScoreBadge score={project.score ?? 0} verdict={project.verdict ?? null} />
        ) : (
          <span
            title={statusLabel(project.status)}
            className="bg-card text-foreground shadow-card block min-w-0 truncate rounded-full px-2.5 py-1 text-xs font-medium"
          >
            {statusLabel(project.status)}
          </span>
        )}
      </div>

      <div className="absolute inset-x-0 bottom-0 p-3 sm:p-4">
        <h3
          className={cn(
            "line-clamp-2 text-sm leading-snug font-semibold",
            withImage ? "text-on-video" : "text-foreground",
          )}
        >
          {/* Растянутая ссылка: нажатие по всей карточке открывает проект. */}
          <Link
            href={`/projects/${project.id}`}
            aria-label={formatMessage(text.open, { title })}
            className="after:rounded-card focus-visible:after:ring-ring after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-inset"
          >
            {title}
          </Link>
        </h3>
        <p className={cn("mt-1 text-xs", withImage ? "text-on-video" : "text-muted-foreground")}>
          {project.mode === "clipping" ? `${text.modes.clipping} · ` : ""}
          {date}
        </p>
      </div>

      {/* «Открыть отчёт» при наведении и фокусе; нажатие уходит в растянутую ссылку. */}
      <span
        aria-hidden="true"
        className="bg-card text-primary shadow-raised pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full px-4 py-2 text-sm font-medium whitespace-nowrap opacity-0 transition-opacity duration-150 group-focus-within:opacity-100 group-hover:opacity-100"
      >
        {checked ? text.openReport : text.openProject}
      </span>

      <CardMenu projectId={project.id} title={title} />
    </article>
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
        className="bg-card text-foreground shadow-card hover:bg-muted focus-visible:ring-ring flex h-9 w-9 cursor-pointer items-center justify-center rounded-full transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
      >
        <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
      </button>
      {open ? (
        <div
          role="menu"
          className="bg-card shadow-overlay rounded-control animate-scale-in absolute top-full right-0 origin-top-right mt-1 min-w-40 p-1"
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
      {confirming ? (
        <ConfirmDialog
          title={formatMessage(text.deleteTitle, { title })}
          description={removal.isError ? text.deleteError : text.deleteConfirm}
          confirmLabel={messages.common.delete}
          confirmDisabled={removal.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => removal.mutate()}
        />
      ) : null}
    </div>
  );
}
