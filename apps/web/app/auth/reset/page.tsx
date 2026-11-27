import { ResetForm } from "./reset-form";

/** Новый пароль: сюда ведёт ссылка из письма «Забыли пароль?» (сессия уже есть). */
export default function ResetPage() {
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <ResetForm />
    </main>
  );
}
