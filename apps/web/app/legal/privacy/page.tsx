import type { Metadata } from "next";

import { LegalPage } from "@/components/legal-page";
import { getMessages } from "@/lib/i18n";
import { getServerMessages } from "@/lib/locale-server";

const document = getMessages().legal.privacy;

export const metadata: Metadata = { title: document.title };

export default async function Page() {
  const messages = await getServerMessages();
  return (
    <LegalPage
      document={document}
      onlyRussianNote={messages.locale.legalOnlyRussian || undefined}
    />
  );
}
