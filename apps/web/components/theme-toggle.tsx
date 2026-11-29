"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";
import { switchTheme } from "@/lib/motion";

/** Солнце/луна рядом с профилем. Значок выбирает CSS (.theme-icon-*), а не состояние React. */
export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const messages = getMessages();

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={messages.topbar.toggleTheme}
      title={messages.topbar.toggleTheme}
      onClick={() => switchTheme(() => setTheme(resolvedTheme === "dark" ? "light" : "dark"))}
    >
      <Moon className="theme-icon-light h-5 w-5" aria-hidden="true" />
      <Sun className="theme-icon-dark h-5 w-5" aria-hidden="true" />
    </Button>
  );
}
