"use client";

import { useQuery } from "@tanstack/react-query";
import { LoaderCircle, X } from "lucide-react";
import Link from "next/link";
import { useId, useState, type FormEvent, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import { ChoiceChip } from "@/components/ui/choice-chip";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  createCalendarPost,
  deleteCalendarPost,
  listProjects,
  updateCalendarPost,
} from "@/lib/api-client";
import type { CalendarPost, PostPlatform, PostStatus } from "@/lib/api-types";
import { getMessages } from "@/lib/i18n";
import { projectsQueryOptions } from "@/lib/projects-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.calendarPage;
export const PLATFORMS: readonly PostPlatform[] = ["tiktok", "instagram_reels", "youtube_shorts"];
const STATUSES: readonly PostStatus[] = ["planned", "published"];
const projectsDeps = { getAccessToken: getBrowserAccessToken, fetchProjects: listProjects };

interface PostDialogProps {
  /** Существующий пункт или null — новый на дату `date`. */
  post: CalendarPost | null;
  date: string;
  onClose: () => void;
  onSaved: () => void;
}

/** Окно пункта плана: дата, проект или идея, платформа, статус, заметка. */
export function PostDialog({ post, date, onClose, onSaved }: PostDialogProps) {
  const id = useId();
  const projects = useQuery(projectsQueryOptions({ limit: 100 }, projectsDeps));
  const choices = (projects.data?.items ?? []).filter((item) => item.mode === "review");
  const [kind, setKind] = useState<"project" | "idea">(
    post
      ? post.project
        ? "project"
        : "idea"
      : choices.length || projects.isPending
        ? "project"
        : "idea",
  );
  const [projectId, setProjectId] = useState(post?.project?.id ?? "");
  const [title, setTitle] = useState(post?.title ?? "");
  const [note, setNote] = useState(post?.note ?? "");
  const [platform, setPlatform] = useState<PostPlatform>(post?.platform ?? "tiktok");
  const [status, setStatus] = useState<PostStatus>(post?.status ?? "planned");
  const [plannedDate, setPlannedDate] = useState(post?.planned_date ?? date);
  const [plannedTime, setPlannedTime] = useState(post?.planned_time?.slice(0, 5) ?? "");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    const project = kind === "project" ? projectId || null : null;
    if (!project && !title.trim()) {
      setError(text.subjectRequired);
      return;
    }
    setPending(true);
    setError(null);
    const token = await getBrowserAccessToken();
    if (!token) {
      setPending(false);
      setError(messages.home.errors.sessionExpired);
      return;
    }
    const body = {
      project_id: project,
      title: kind === "idea" ? title.trim() : "",
      note: note.trim(),
      platform,
      status,
      planned_date: plannedDate,
      planned_time: plannedTime ? `${plannedTime}:00` : null,
    };
    const result = post
      ? await updateCalendarPost(token, post.id, body)
      : await createCalendarPost(token, body);
    setPending(false);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    onSaved();
  }

  async function remove() {
    if (!post) return;
    setPending(true);
    const token = await getBrowserAccessToken();
    const result = token
      ? await deleteCalendarPost(token, post.id)
      : { ok: false as const, status: null, message: messages.home.errors.sessionExpired };
    setPending(false);
    setConfirmDelete(false);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    onSaved();
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape" && !confirmDelete) {
      event.stopPropagation();
      onClose();
    }
  }

  return (
    <div
      className="animate-fade-in bg-overlay fixed inset-0 z-50 flex items-end justify-center backdrop-blur-sm sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        onKeyDown={onKeyDown}
        onClick={(event) => event.stopPropagation()}
        className="surface animate-rise-in shadow-overlay max-h-[92dvh] w-full max-w-lg overflow-y-auto rounded-b-none p-5 sm:rounded-b-[inherit] md:p-6"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id={`${id}-title`} className="text-lg font-semibold">
            {post ? text.dialogEdit : text.dialogNew}
          </h2>
          <Button variant="ghost" size="icon" aria-label={messages.common.cancel} onClick={onClose}>
            <X className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>

        <form onSubmit={save} className="mt-4 space-y-5" noValidate>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor={`${id}-date`} className="text-sm font-medium">
                {text.date}
              </label>
              <Input
                id={`${id}-date`}
                type="date"
                required
                value={plannedDate}
                onChange={(event) => setPlannedDate(event.target.value)}
                className="mt-1.5 px-3"
              />
            </div>
            <div>
              <label htmlFor={`${id}-time`} className="text-sm font-medium">
                {text.time}
              </label>
              <Input
                id={`${id}-time`}
                type="time"
                value={plannedTime}
                onChange={(event) => setPlannedTime(event.target.value)}
                className="mt-1.5 px-3"
              />
            </div>
          </div>

          <div role="radiogroup" aria-label={text.project} className="flex flex-wrap gap-2">
            <ChoiceChip
              label={text.kindProject}
              selected={kind === "project"}
              onClick={() => setKind("project")}
            />
            <ChoiceChip
              label={text.kindIdea}
              selected={kind === "idea"}
              onClick={() => setKind("idea")}
            />
          </div>

          {kind === "project" ? (
            <div>
              <label htmlFor={`${id}-project`} className="text-sm font-medium">
                {text.project}
              </label>
              {choices.length === 0 && !projects.isPending ? (
                <p className="text-muted-foreground mt-1.5 text-sm">{text.noProjects}</p>
              ) : (
                <Select
                  id={`${id}-project`}
                  value={projectId}
                  onChange={(event) => setProjectId(event.target.value)}
                  className="mt-1.5"
                >
                  <option value="">{text.projectPlaceholder}</option>
                  {choices.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.title || messages.projects.openProject}
                      {item.score !== null && item.score !== undefined
                        ? ` · ${item.score}/100`
                        : ` · ${text.notChecked}`}
                    </option>
                  ))}
                </Select>
              )}
            </div>
          ) : (
            <div>
              <label htmlFor={`${id}-idea`} className="text-sm font-medium">
                {text.idea}
              </label>
              <Input
                id={`${id}-idea`}
                value={title}
                maxLength={120}
                placeholder={text.ideaPlaceholder}
                onChange={(event) => setTitle(event.target.value)}
                className="mt-1.5"
              />
            </div>
          )}

          <fieldset>
            <legend className="text-sm font-medium">{text.platform}</legend>
            <div role="radiogroup" aria-label={text.platform} className="mt-2 flex flex-wrap gap-2">
              {PLATFORMS.map((item) => (
                <ChoiceChip
                  key={item}
                  label={text.platforms[item]}
                  selected={platform === item}
                  onClick={() => setPlatform(item)}
                />
              ))}
            </div>
          </fieldset>

          <fieldset>
            <legend className="text-sm font-medium">{text.status}</legend>
            <div role="radiogroup" aria-label={text.status} className="mt-2 flex flex-wrap gap-2">
              {STATUSES.map((item) => (
                <ChoiceChip
                  key={item}
                  label={text.statuses[item]}
                  selected={status === item}
                  onClick={() => setStatus(item)}
                />
              ))}
            </div>
          </fieldset>

          <div>
            <label htmlFor={`${id}-note`} className="text-sm font-medium">
              {text.note}
            </label>
            <Input
              id={`${id}-note`}
              value={note}
              maxLength={500}
              placeholder={text.notePlaceholder}
              onChange={(event) => setNote(event.target.value)}
              className="mt-1.5"
            />
          </div>

          {post?.project && post.status === "published" ? (
            <Link
              href={`/projects/${post.project.id}#results`}
              className="text-primary inline-flex min-h-10 items-center text-sm font-medium underline-offset-2 hover:underline"
            >
              {text.logResult}
            </Link>
          ) : null}

          {error ? (
            <p role="alert" className="text-danger text-sm">
              {error}
            </p>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2">
            {post ? (
              <Button
                type="button"
                variant="danger"
                disabled={pending}
                onClick={() => setConfirmDelete(true)}
              >
                {text.delete}
              </Button>
            ) : (
              <span />
            )}
            <Button type="submit" disabled={pending}>
              {pending ? (
                <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : null}
              {text.save}
            </Button>
          </div>
        </form>
      </div>
      {confirmDelete ? (
        <ConfirmDialog
          title={text.deleteConfirmTitle}
          description={text.deleteConfirm}
          confirmLabel={text.delete}
          confirmDisabled={pending}
          onConfirm={() => void remove()}
          onCancel={() => setConfirmDelete(false)}
        />
      ) : null}
    </div>
  );
}
