import { ProjectView } from "@/components/review/project-view";

export default async function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <div className="mx-auto w-full max-w-5xl">
      <ProjectView projectId={id} />
    </div>
  );
}
