import type { Metadata } from "next";
import type { ReactNode } from "react";

import { defaultLocale, getMessages } from "@/lib/i18n";

import "./globals.css";

const messages = getMessages();

export const metadata: Metadata = {
  title: messages.app.name,
  description: messages.app.description,
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang={defaultLocale}>
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
