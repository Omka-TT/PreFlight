"use client";

import { useQuery } from "@tanstack/react-query";
import { CircleAlert, FolderOpen, SearchX } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ProjectCard } from "@/components/projects/project-card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { listProjects } from "@/lib/api-client";
import { getMessages } from "@/lib/i18n";
import { staggerStyle } from "@/lib/motion";
import { projectsQueryOptions } from "@/lib/projects-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();

const browserDeps = { getAccessToken: getBrowserAccessToken, fetchProjects: listProjects };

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
        className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3 xl:grid-cols-4"
      >
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="rounded-card aspect-[3/4]" />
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
    <ul className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3 xl:grid-cols-4">
      {projects.data.items.map((project, index) => (
        // min-w-0: длинное название не растягивает колонку за край экрана.
        <li
          key={project.id}
          className="animate-rise-in stagger min-w-0"
          style={staggerStyle(index)}
        >
          <ProjectCard project={project} />
        </li>
      ))}
    </ul>
  );
}
