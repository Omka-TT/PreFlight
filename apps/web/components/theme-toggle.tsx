"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const messages = getMessages();

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={messages.topbar.toggleTheme}
      title={messages.topbar.toggleTheme}
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
    >
      {/* Иконка выбирается через CSS, чтобы разметка сервера и браузера совпадала. */}
      <Sun className="hidden h-5 w-5 dark:block" aria-hidden="true" />
      <Moon className="h-5 w-5 dark:hidden" aria-hidden="true" />
    </Button>
  );
}
