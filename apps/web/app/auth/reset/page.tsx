import { ResetForm } from "./reset-form";
import { Logo } from "@/components/logo";

/** Новый пароль: сюда ведёт ссылка из письма «Забыли пароль?» (сессия уже есть). */
export default function ResetPage() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 p-4">
      <Logo />
      <ResetForm />
    </main>
  );
}
