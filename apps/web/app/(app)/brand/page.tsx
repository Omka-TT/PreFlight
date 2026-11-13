import { Palette } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function BrandPage() {
  const section = getMessages().sections.brand;
  return (
    <SectionPage
      title={section.title}
      icon={Palette}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
