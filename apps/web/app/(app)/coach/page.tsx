import { MessageCircle } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function CoachPage() {
  const section = getMessages().sections.coach;
  return (
    <SectionPage
      title={section.title}
      icon={MessageCircle}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
