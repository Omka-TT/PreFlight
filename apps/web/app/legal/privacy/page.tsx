import type { Metadata } from "next";

import { LegalPage } from "@/components/legal-page";
import { getMessages } from "@/lib/i18n";

const document = getMessages().legal.privacy;

export const metadata: Metadata = { title: document.title };

export default function Page() {
  return <LegalPage document={document} />;
}
