import { getServerMessages } from "@/lib/locale-server";
import { BillingView } from "@/components/billing/billing-view";

export default async function BillingPage() {
  const section = (await getServerMessages()).sections.billing;
  return (
    <div className="mx-auto w-full max-w-3xl">
      <h1 className="text-2xl font-semibold tracking-tight">{section.title}</h1>
      <div className="mt-6">
        <BillingView />
      </div>
    </div>
  );
}
