import type { Metadata } from "next";

import { LegalPage } from "@/components/legal-page";
import { getServerMessages } from "@/lib/locale-server";

// Документ — на языке пользователя (ru, en, ky), как и весь интерфейс.
export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.legal.privacy.title };
}

export default async function Page() {
  const messages = await getServerMessages();
  return <LegalPage text={messages.legal} document={messages.legal.privacy} />;
}
