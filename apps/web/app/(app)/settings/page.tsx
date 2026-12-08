import Link from "next/link";

import { getServerMessages } from "@/lib/locale-server";
import { DeleteData } from "@/components/settings/delete-data";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { DisplayNameForm } from "@/components/settings/display-name";

/** Настройки: имя, документы и управление данными. */
export default async function SettingsPage() {
  const messages = await getServerMessages();
  const text = messages.settings;
  return (
    <div className="mx-auto w-full max-w-5xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">{messages.sections.settings.title}</h1>
      <DisplayNameForm />
      <section className="surface animate-rise-in p-5 md:p-6">
        <h2 className="text-lg font-semibold">{messages.locale.settingsTitle}</h2>
        <p className="text-muted-foreground mt-1 text-sm">{messages.locale.settingsHint}</p>
        <LocaleSwitcher persist align="start" className="surface mt-4 px-1" />
      </section>
      <section className="surface animate-rise-in p-5 md:p-6">
        <h2 className="text-lg font-semibold">{text.documents}</h2>
        <ul className="mt-2 space-y-1 text-sm">
          <li>
            <Link
              href="/legal/terms"
              className="text-primary inline-flex min-h-10 items-center underline-offset-2 hover:underline md:min-h-0"
            >
              {text.terms}
            </Link>
          </li>
          <li>
            <Link
              href="/legal/privacy"
              className="text-primary inline-flex min-h-10 items-center underline-offset-2 hover:underline md:min-h-0"
            >
              {text.privacy}
            </Link>
          </li>
        </ul>
      </section>
      <DeleteData />
    </div>
  );
}
