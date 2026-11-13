import { Upload } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function HomePage() {
  const section = getMessages().sections.home;
  return (
    <SectionPage
      title={section.title}
      icon={Upload}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
