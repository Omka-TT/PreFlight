"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Film, FolderOpen, Link2, SearchX, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { deleteProject, listProjects } from "@/lib/api-client";
import type { Project } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { PROJECTS_QUERY_KEY, projectsQueryOptions } from "@/lib/projects-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const dateFormatter = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium" });

const browserDeps = { getAccessToken: getBrowserAccessToken, fetchProjects: listProjects };

type KnownStatus = Exclude<keyof typeof messages.projects.status, "unknown">;

function statusLabel(status: string): string {
  const labels = messages.projects.status;
  return status in labels ? labels[status as KnownStatus] : labels.unknown;
}

interface ProjectGridProps {
  query?: string;
  limit?: number;
  emptyTitle: string;
  emptyDescription: string;
}

/** Сетка проектов со всеми состояниями: загрузка, пусто, ошибка, данные. */
export function ProjectGrid({ query, limit, emptyTitle, emptyDescription }: ProjectGridProps) {
  const projects = useQuery(projectsQueryOptions({ q: query, limit }, browserDeps));

  if (projects.isPending) {
    return (
      <div
        role="status"
        aria-label={messages.common.loading}
        className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
      >
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="rounded-card h-56" />
        ))}
      </div>
    );
  }

  if (projects.isError) {
    return (
      <div role="alert">
        <EmptyState
          icon={CircleAlert}
          title={messages.projects.loadError}
          description={projects.error.message}
          action={
            <Button disabled={projects.isFetching} onClick={() => void projects.refetch()}>
              {messages.common.retry}
            </Button>
          }
        />
      </div>
    );
  }

  if (projects.data.items.length === 0) {
    return query ? (
      <EmptyState
        icon={SearchX}
        title={messages.projects.emptySearchTitle}
        description={messages.projects.emptySearchDescription}
      />
    ) : (
      <EmptyState icon={FolderOpen} title={emptyTitle} description={emptyDescription} />
    );
  }

  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {projects.data.items.map((project) => (
        <li key={project.id}>
          <ProjectCard project={project} />
        </li>
      ))}
    </ul>
  );
}

function ProjectCard({ project }: { project: Project }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const title = project.title || messages.home.untitled;
  const SourceIcon = project.source_type === "youtube" ? Link2 : Film;

  const removal = useMutation({
    mutationFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await deleteProject(token, project.id);
      if (!result.ok) {
        throw new Error(result.message);
      }
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [PROJECTS_QUERY_KEY] }),
  });

  return (
    <article className="rounded-card border-border bg-card flex h-full flex-col overflow-hidden border">
      <div className="bg-muted text-muted-foreground flex h-28 items-center justify-center">
        <SourceIcon className="h-8 w-8" aria-hidden="true" />
      </div>
      <div className="flex flex-1 flex-col p-4">
        <h3 className="truncate text-sm font-semibold" title={title}>
          <Link
            href={`/projects/${project.id}`}
            aria-label={formatMessage(messages.projects.open, { title })}
            className="hover:text-primary focus-visible:ring-ring rounded-sm focus-visible:ring-2 focus-visible:outline-none"
          >
            {title}
          </Link>
        </h3>
        <p className="text-muted-foreground mt-1 text-xs">
          {messages.projects.modes[project.mode]} ·{" "}
          {dateFormatter.format(new Date(project.created_at))}
        </p>
        <p className="mt-2 text-xs">{statusLabel(project.status)}</p>

        <div className="mt-auto flex items-center justify-end gap-2 pt-3">
          {removal.isError ? (
            <p role="alert" className="text-danger mr-auto text-xs">
              {messages.projects.deleteError}
            </p>
          ) : null}
          {confirming ? (
            <>
              <span className="mr-auto text-xs">{messages.projects.deleteConfirm}</span>
              <Button
                variant="ghost"
                size="sm"
                disabled={removal.isPending}
                onClick={() => setConfirming(false)}
              >
                {messages.common.cancel}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                className="text-danger"
                disabled={removal.isPending}
                onClick={() => removal.mutate()}
              >
                {messages.common.delete}
              </Button>
            </>
          ) : (
            <Button
              variant="ghost"
              size="icon"
              aria-label={formatMessage(messages.projects.deleteLabel, { title })}
              title={messages.common.delete}
              onClick={() => {
                removal.reset();
                setConfirming(true);
              }}
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}
