import { Settings } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function SettingsPage() {
  const section = getMessages().sections.settings;
  return (
    <SectionPage
      title={section.title}
      icon={Settings}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
