import { getMessages } from "@/lib/i18n";
import { queryOptions } from "@tanstack/react-query";

import type { ApiResult } from "@/lib/api-client";
import type { ProjectList } from "@/lib/api-types";

export const PROJECTS_QUERY_KEY = "projects";

export interface ProjectsQueryDeps {
  getAccessToken: () => Promise<string | null>;
  fetchProjects: (
    token: string,
    params: { q?: string; limit?: number },
  ) => Promise<ApiResult<ProjectList>>;
}

/** Список проектов пользователя. Кеш очищается при выходе (см. UserMenu). */
export function projectsQueryOptions(
  params: { q?: string; limit?: number },
  deps: ProjectsQueryDeps,
) {
  const q = params.q?.trim() || undefined;
  return queryOptions({
    queryKey: [PROJECTS_QUERY_KEY, { q: q ?? "", limit: params.limit ?? null }] as const,
    queryFn: async (): Promise<ProjectList> => {
      const token = await deps.getAccessToken();
      if (!token) {
        throw new Error(getMessages().home.errors.sessionExpired);
      }
      const result = await deps.fetchProjects(token, { q, limit: params.limit });
      if (!result.ok) {
        throw new Error(result.message);
      }
      return result.data;
    },
    retry: 2,
    staleTime: 10_000,
  });
}
