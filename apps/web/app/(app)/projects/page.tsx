import { AccuracyCard } from "@/components/projects/accuracy-card";
import { getServerMessages } from "@/lib/locale-server";
import { ProjectGrid } from "@/components/projects/project-grid";
import { formatMessage } from "@/lib/i18n";

const PROJECTS_PAGE_LIMIT = 100;

export default async function ProjectsPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string | string[] }>;
}) {
  const { q } = await searchParams;
  const query = (Array.isArray(q) ? q[0] : q)?.trim() || undefined;
  const messages = await getServerMessages();
  const section = messages.sections.projects;

  return (
    <div className="mx-auto w-full max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">{section.title}</h1>
      {query ? (
        <p className="text-muted-foreground mt-2 text-sm">
          {formatMessage(messages.projects.searchResults, { query })}
        </p>
      ) : null}
      <div className="mt-6">
        <AccuracyCard />
      </div>
      <div className="mt-6">
        <ProjectGrid
          query={query}
          limit={PROJECTS_PAGE_LIMIT}
          emptyTitle={section.emptyTitle}
          emptyDescription={section.emptyDescription}
        />
      </div>
    </div>
  );
}
