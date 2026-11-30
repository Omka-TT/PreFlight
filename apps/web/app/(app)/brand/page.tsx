import { BrandForm } from "@/components/brand/brand-form";
import { getServerMessages } from "@/lib/locale-server";

/** «Бренд»: профиль канала (ниша, аудитория, тон, цель, платформы). */
export default async function BrandPage() {
  const messages = await getServerMessages();
  return (
    <div className="mx-auto w-full max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{messages.sections.brand.title}</h1>
        <p className="text-muted-foreground mt-2 text-sm">{messages.brandPage.subtitle}</p>
      </div>
      <BrandForm />
    </div>
  );
}
