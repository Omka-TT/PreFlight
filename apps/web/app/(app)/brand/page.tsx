import { Palette } from "lucide-react";

import { getServerMessages } from "@/lib/locale-server";
import { ComingSoon } from "@/components/coming-soon";

export default async function BrandPage() {
  const messages = await getServerMessages();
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
