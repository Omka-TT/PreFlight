import { redirect } from "next/navigation";

/** Лендинг появится на этапе 12. Пока корень ведёт в приложение (proxy.ts отправит гостя на вход). */
export default function RootPage() {
  redirect("/home");
}
