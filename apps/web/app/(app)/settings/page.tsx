import Link from "next/link";

import { DeleteData } from "@/components/settings/delete-data";
import { DisplayNameForm } from "@/components/settings/display-name";
import { getMessages } from "@/lib/i18n";

/** Настройки: имя, документы и управление данными. */
export default function SettingsPage() {
  const messages = getMessages();
  const text = messages.settings;
  return (
    <div className="mx-auto w-full max-w-5xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">{messages.sections.settings.title}</h1>
      <DisplayNameForm />
      <section className="surface animate-rise-in p-5 md:p-6">
        <h2 className="text-lg font-semibold">{text.documents}</h2>
        <ul className="mt-2 space-y-1 text-sm">
          <li>
            <Link href="/legal/terms" className="text-primary underline-offset-2 hover:underline">
              {text.terms}
            </Link>
          </li>
          <li>
            <Link href="/legal/privacy" className="text-primary underline-offset-2 hover:underline">
              {text.privacy}
            </Link>
          </li>
        </ul>
      </section>
      <DeleteData />
    </div>
  );
}
