import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import type { ReactNode } from "react";

import { Providers } from "@/components/providers";
import { LocaleProvider } from "@/lib/locale-context";
import { getRequestLocale, getServerMessages } from "@/lib/locale-server";

import "./globals.css";

const inter = Inter({
  // cyrillic-ext — кыргызские ө, ү, ң: без него они рисовались запасным шрифтом.
  subsets: ["latin", "cyrillic", "cyrillic-ext"],
  variable: "--font-inter",
  display: "swap",
});

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.app.name, description: messages.app.description };
}

// Телефон: env(safe-area-inset-*) у нижнего меню учитывает «полоску» iPhone.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default async function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  // Язык: выбранный (cookie), иначе язык браузера; <html lang> читает и браузерная часть.
  const locale = await getRequestLocale();
  return (
    // next-themes меняет класс на <html> до гидратации, поэтому suppressHydrationWarning.
    <html lang={locale} className={inter.variable} suppressHydrationWarning>
      <body className="min-h-screen font-sans antialiased">
        <LocaleProvider locale={locale}>
          <Providers>{children}</Providers>
        </LocaleProvider>
      </body>
    </html>
  );
}
