import { CreditCard } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function BillingPage() {
  const section = getMessages().sections.billing;
  return (
    <SectionPage
      title={section.title}
      icon={CreditCard}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
