import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import type { ApiResult } from "@/lib/api-client";
import type { ProjectList } from "@/lib/api-types";
import { projectsQueryOptions } from "@/lib/projects-query";

const LIST: ProjectList = {
  items: [
    {
      id: "22222222-2222-4222-8222-222222222222",
      mode: "review",
      source_type: "upload",
      source_url: null,
      title: "Ролик",
      status: "uploaded",
      duration: null,
      created_at: "2026-11-13T10:00:00Z",
    },
  ],
};

type FetchProjects = (
  token: string,
  params: { q?: string; limit?: number },
) => Promise<ApiResult<ProjectList>>;

describe("запрос списка проектов", () => {
  it("передаёт токен и обрезанный поисковый запрос", async () => {
    const fetchProjects = vi.fn<FetchProjects>().mockResolvedValue({ ok: true, data: LIST });
    const options = projectsQueryOptions(
      { q: "  ролик ", limit: 8 },
      { getAccessToken: async () => "token", fetchProjects },
    );

    const data = await new QueryClient().fetchQuery({ ...options, retry: false });

    expect(data.items).toHaveLength(1);
    expect(fetchProjects).toHaveBeenCalledWith("token", { q: "ролик", limit: 8 });
  });

  it("завершается ошибкой с текстом бэкенда", async () => {
    const fetchProjects = vi
      .fn<FetchProjects>()
      .mockResolvedValue({ ok: false, status: 502, message: "Хранилище недоступно" });
    const options = projectsQueryOptions(
      {},
      { getAccessToken: async () => "token", fetchProjects },
    );

    await expect(new QueryClient().fetchQuery({ ...options, retry: false })).rejects.toThrow(
      "Хранилище недоступно",
    );
  });

  it("не обращается к API без сессии", async () => {
    const fetchProjects = vi.fn<FetchProjects>();
    const options = projectsQueryOptions({}, { getAccessToken: async () => null, fetchProjects });

    await expect(new QueryClient().fetchQuery({ ...options, retry: false })).rejects.toThrow();
    expect(fetchProjects).not.toHaveBeenCalled();
  });

  it("разные поисковые запросы кешируются отдельно", () => {
    const deps = { getAccessToken: vi.fn(), fetchProjects: vi.fn() };

    expect(projectsQueryOptions({ q: "a" }, deps).queryKey).not.toEqual(
      projectsQueryOptions({ q: "b" }, deps).queryKey,
    );
  });
});
