import { FolderOpen } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function ProjectsPage() {
  const section = getMessages().sections.projects;
  return (
    <SectionPage
      title={section.title}
      icon={FolderOpen}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
