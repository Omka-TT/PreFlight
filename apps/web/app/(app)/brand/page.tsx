import { Palette } from "lucide-react";

import { ComingSoon } from "@/components/coming-soon";
import { getMessages } from "@/lib/i18n";

export default function BrandPage() {
  const messages = getMessages();
  const copy = messages.comingSoon.brand;
  return (
    <ComingSoon
      feature="brand"
      title={messages.sections.brand.title}
      icon={Palette}
      description={copy.description}
      points={copy.points}
    />
  );
}
