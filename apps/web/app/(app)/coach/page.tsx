import { getServerMessages } from "@/lib/locale-server";
import { CoachChat } from "@/components/coach/coach-chat";

/**
 * Общий чат тренера на весь экран, как в ChatGPT (решение владельца 08.12.2026): без карточки
 * и заголовка, переписка во всю ширину, поле ввода внизу. На телефоне страница закреплена между
 * верхней панелью (4rem) и нижним меню (3.5rem и рамка 1px, плюс «полоска» iPhone); на
 * компьютере — высота экрана без верхней панели и отступов main (по 2rem сверху и снизу).
 */
export default async function CoachPage() {
  const section = (await getServerMessages()).sections.coach;
  return (
    <div className="bg-background fixed inset-x-0 top-16 bottom-[calc(3.5625rem+env(safe-area-inset-bottom))] z-10 flex flex-col md:static md:-my-4 md:h-[calc(100dvh-6rem)]">
      <h1 className="sr-only">{section.title}</h1>
      <CoachChat className="flex-1" projectId={null} layout="page" />
    </div>
  );
}
