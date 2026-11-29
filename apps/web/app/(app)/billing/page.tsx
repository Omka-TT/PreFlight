import { BillingView } from "@/components/billing/billing-view";
import { getMessages } from "@/lib/i18n";

export default function BillingPage() {
  const section = getMessages().sections.billing;
  return (
    <div className="mx-auto w-full max-w-3xl">
      <h1 className="text-2xl font-semibold tracking-tight">{section.title}</h1>
      <div className="mt-6">
        <BillingView />
      </div>
    </div>
  );
}
