"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  Lightbulb,
  LoaderCircle,
  MessageCircle,
  RotateCcw,
  Send,
  Sparkles,
  Square,
} from "lucide-react";
import {
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type Ref,
} from "react";

import { PayLink } from "@/components/billing/pay-link";
import { StaggerGroup, StaggerGroupItem } from "@/components/motion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { clearConversation, decideAction, getConversation } from "@/lib/api-client";
import type { ChatMessage, ChatRequest, Conversation, QuickAction } from "@/lib/api-types";
import {
  STREAM_TIMEOUT,
  streamChat,
  streamGreeting,
  type ActionCard,
  type AgentEvent,
} from "@/lib/agent-stream";
import { readMeta, segmentMessage } from "@/lib/coach-format";
import {
  isFreshAnswer,
  markFreshAnswer,
  parseHighlights,
  stripHighlights,
} from "@/lib/coach-highlights";
import { dateFormat } from "@/lib/format";
import { staggerStyle } from "@/lib/motion";
import { formatMessage, getMessages } from "@/lib/i18n";
import { coachErrorText } from "@/lib/user-errors";
import { formatTimecode, formatViews, PROJECT_STATUS_QUERY_KEY } from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { showDevBadges } from "@/lib/dev-badges";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.coach;
const QUICK_ACTIONS: readonly QuickAction[] = ["priorities", "rewrite_hook", "caption"];
const COMPARE_ACTION: QuickAction = "compare";
const MESSAGE_MAX_CHARS = 2000;
const GREETING_POLL_MS = 2_000;

export const COACH_QUERY_KEY = "coach-conversation";

export interface CoachRequest {
  adviceId?: string;
  quickAction?: QuickAction;
}

/** Методы чата для панели: вызываются из обработчиков нажатий, а не из эффектов. */
export interface CoachChatHandle {
  /** Открытие панели: если по отчёту ещё нет первого сообщения с планом, тренер его пишет. */
  open: () => Promise<void>;
  /** «Исправить с тренером» у совета или быстрое действие. */
  ask: (request: CoachRequest) => Promise<void>;
}

interface LiveAnswer {
  kind: "chat" | "greeting";
  userText: string | null;
  text: string;
  tool: string | null;
  retracting: boolean;
  rewriting: boolean;
  actions: ActionCard[];
}

/** Ответ не получен: текст ошибки, запрос для «Повторить» и вопрос, чтобы он не пропал. */
interface ChatFailure {
  message: string;
  retry: ChatRequest | null;
  question: string | null;
}

interface CoachChatProps {
  projectId: string | null;
  canCompare?: boolean;
  ref?: Ref<CoachChatHandle>;
  onSeek?: (seconds: number) => void;
  onAdvice?: (adviceId: string) => void;
  className?: string;
  /** panel — панель рядом с отчётом; page — страница «Тренер» на весь экран, как в ChatGPT. */
  layout?: "panel" | "page";
}

// Дата обновления лимита тренера (конец периода или 1-е число месяца, UTC).
const resetDate = dateFormat({ day: "numeric", month: "long", timeZone: "UTC" });

function conversationKey(projectId: string | null) {
  return [COACH_QUERY_KEY, projectId ?? "general"] as const;
}

async function requireToken(): Promise<string> {
  const token = await getBrowserAccessToken();
  if (!token) {
    throw new Error(messages.home.errors.sessionExpired);
  }
  return token;
}

function isActionCard(value: unknown): value is ActionCard {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { id?: unknown }).id === "string" &&
    ((value as { kind?: unknown }).kind === "recheck" ||
      (value as { kind?: unknown }).kind === "log_result")
  );
}

/** Чат с тренером: история, поток ответа, быстрые кнопки, карточки подтверждения. */
function conversationQuery(projectId: string | null) {
  return {
    queryKey: conversationKey(projectId),
    queryFn: async (): Promise<Conversation> => {
      const result = await getConversation(await requireToken(), projectId);
      if (!result.ok) {
        throw new Error(result.message);
      }
      return result.data;
    },
  };
}

export function CoachChat({
  projectId,
  canCompare = false,
  ref,
  onSeek,
  onAdvice,
  className,
  layout = "panel",
}: CoachChatProps) {
  const page = layout === "page";
  const quickActions = canCompare ? [...QUICK_ACTIONS, COMPARE_ACTION] : QUICK_ACTIONS;
  const queryClient = useQueryClient();
  const key = conversationKey(projectId);
  const conversation = useQuery({
    ...conversationQuery(projectId),
    refetchInterval: (query) =>
      query.state.data?.greeting === "pending" ? GREETING_POLL_MS : false,
  });
  const [live, setLive] = useState<LiveAnswer | null>(null);
  const [error, setError] = useState<ChatFailure | null>(null);
  const [draft, setDraft] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const greetingStarted = useRef(false);
  // Состояние live в замыканиях методов может отставать: занятость — ещё и в ref.
  const busyRef = useRef(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const liveRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // Прокрутка за ответом: пока автор не прокрутил переписку сам.
  const followRef = useRef(true);
  const lastScrollRef = useRef(0);
  const scrolledInitially = useRef(false);
  const busy = live !== null;

  useEffect(() => () => abortRef.current?.abort(), []);

  // Открытие переписки — к последнему сообщению (один раз; дальше позицию не трогаем).
  const loaded = conversation.data !== undefined;
  useLayoutEffect(() => {
    const box = scrollRef.current;
    if (!loaded || !box || scrolledInitially.current) return;
    scrolledInitially.current = true;
    box.scrollTop = box.scrollHeight;
    lastScrollRef.current = box.scrollTop;
  }, [loaded]);

  // Новый ответ: снова следим за ним.
  useLayoutEffect(() => {
    if (busy) followRef.current = true;
  }, [busy]);

  // Ответ пишется: прокрутка вниз за текстом, но не дальше начала вопроса и ответа —
  // длинный ответ читается сверху, без рывков к его концу. Только контейнер переписки,
  // страница не прокручивается.
  useLayoutEffect(() => {
    const box = scrollRef.current;
    const start = liveRef.current;
    if (!box || !start || !followRef.current) return;
    const bottom = box.scrollHeight - box.clientHeight;
    const target = Math.min(bottom, Math.max(0, start.offsetTop - 12));
    if (target > box.scrollTop) {
      box.scrollTop = target;
      lastScrollRef.current = box.scrollTop;
    }
  }, [busy, live?.text, live?.tool, live?.rewriting, live?.retracting, live?.actions.length]);

  // Ошибка появляется внизу переписки — показать её.
  useLayoutEffect(() => {
    const box = scrollRef.current;
    if (!error || !box) return;
    box.scrollTop = box.scrollHeight;
    lastScrollRef.current = box.scrollTop;
  }, [error]);

  function onScroll() {
    const box = scrollRef.current;
    if (!box) return;
    // Автор прокрутил вверх сам — больше не тянем переписку за ответом.
    if (box.scrollTop < lastScrollRef.current - 8) followRef.current = false;
    lastScrollRef.current = box.scrollTop;
  }

  // Поле ввода растёт с текстом до шести строк.
  useLayoutEffect(() => {
    const input = inputRef.current;
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
  }, [draft]);

  async function run(kind: LiveAnswer["kind"], body: ChatRequest | null, userText: string | null) {
    if (busyRef.current) return;
    busyRef.current = true;
    try {
      await runStream(kind, body, userText);
    } finally {
      busyRef.current = false;
    }
  }

  async function runStream(
    kind: LiveAnswer["kind"],
    body: ChatRequest | null,
    userText: string | null,
  ) {
    let token: string;
    try {
      token = await requireToken();
    } catch (exc) {
      setError({ message: (exc as Error).message, retry: body, question: userText });
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setError(null);
    setLive({
      kind,
      userText,
      text: "",
      tool: null,
      retracting: false,
      rewriting: false,
      actions: [],
    });
    let failure: { message: string; retryable: boolean } | null = null;
    const onEvent = (event: AgentEvent) => {
      if (event.type === "text") {
        setLive((state) =>
          state
            ? { ...state, text: state.text + event.delta, retracting: false, tool: null }
            : state,
        );
      } else if (event.type === "tool") {
        setLive((state) =>
          state ? { ...state, tool: event.status === "start" ? event.label : null } : state,
        );
      } else if (event.type === "retract") {
        setLive((state) => (state ? { ...state, text: "", retracting: true } : state));
      } else if (event.type === "rewriting") {
        setLive((state) => (state ? { ...state, rewriting: true, tool: null } : state));
      } else if (event.type === "replace") {
        setLive((state) =>
          state ? { ...state, text: event.text, rewriting: false, retracting: false } : state,
        );
      } else if (event.type === "action") {
        setLive((state) =>
          state ? { ...state, actions: [...state.actions, event.action] } : state,
        );
      } else if (event.type === "done") {
        // Выделения этого ответа прорисуются один раз, когда он появится в переписке.
        markFreshAnswer(event.message.id);
      } else if (event.type === "error") {
        failure = {
          message: coachErrorText(event.code, event.message),
          retryable: event.retryable,
        };
      }
    };
    const result =
      kind === "greeting" && projectId
        ? await streamGreeting(token, projectId, { signal: controller.signal, onEvent })
        : await streamChat(token, body as ChatRequest, { signal: controller.signal, onEvent });
    abortRef.current = null;
    await queryClient.invalidateQueries({ queryKey: key });
    setLive(null);
    const finalFailure = failure as { message: string; retryable: boolean } | null;
    if (!result.ok && result.message !== "aborted") {
      setError({
        message: result.message === STREAM_TIMEOUT ? text.streamTimeout : result.message,
        retry: kind === "chat" ? body : null,
        question: userText,
      });
    } else if (finalFailure) {
      setError({
        message: finalFailure.message,
        retry: finalFailure.retryable && kind === "chat" ? body : null,
        question: userText,
      });
    }
  }

  function send(body: ChatRequest, userText: string) {
    if (busy) return;
    void run("chat", body, userText);
  }

  useImperativeHandle(ref, () => ({
    open: async () => {
      if (!projectId || greetingStarted.current) return;
      const data = await queryClient.fetchQuery(conversationQuery(projectId));
      if (data.greeting !== "needed" || greetingStarted.current) return;
      greetingStarted.current = true;
      await run("greeting", null, null);
    },
    ask: async (request: CoachRequest) => {
      if (!projectId) return;
      const body: ChatRequest = {
        project_id: projectId,
        advice_id: request.adviceId ?? null,
        quick_action: request.quickAction ?? null,
      };
      const shown = request.quickAction
        ? text.quick[request.quickAction]
        : messages.review.report.coach;
      await run("chat", body, shown);
    },
  }));

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const message = draft.trim();
    if (!message || busy) return;
    setDraft("");
    send({ project_id: projectId, message }, message);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  }

  const usage = conversation.data?.usage;
  const outOfMessages = usage !== undefined && !usage.unlimited && usage.left <= 0;
  const longDialog =
    usage !== undefined && usage.conversation_tokens / usage.conversation_limit >= 0.8;

  return (
    <div className={cn("flex min-h-0 flex-col", className)}>
      <div
        ref={scrollRef}
        onScroll={onScroll}
        className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain"
        aria-live="polite"
      >
        <div
          className={
            page
              ? "mx-auto w-full max-w-3xl space-y-6 px-4 pt-4 pb-6 md:px-6"
              : "space-y-4 p-3 sm:p-4"
          }
        >
          {conversation.isPending ? (
            <div role="status" aria-label={messages.common.loading} className="space-y-3">
              <Skeleton className="h-16" />
              <Skeleton className="ml-auto h-10 w-2/3" />
            </div>
          ) : conversation.isError ? (
            <div role="alert" className="text-sm">
              <p className="text-danger">{text.loadError}</p>
              <Button
                size="sm"
                variant="secondary"
                className="mt-2"
                onClick={() => void conversation.refetch()}
              >
                {messages.common.retry}
              </Button>
            </div>
          ) : (
            <>
              {conversation.data.items.length === 0 && !live ? (
                projectId || conversation.data.greeting === "pending" ? (
                  <p className="text-muted-foreground text-sm">
                    {conversation.data.greeting === "pending" ? text.greetingWriting : text.empty}
                  </p>
                ) : (
                  <CoachWelcome
                    disabled={busy || outOfMessages}
                    onPick={(prompt) => send({ project_id: null, message: prompt }, prompt)}
                  />
                )
              ) : null}
              {conversation.data.items.map((item) => (
                <MessageBubble
                  key={item.id}
                  plain={page}
                  message={item}
                  projectKey={key}
                  onSeek={onSeek}
                  onAdvice={onAdvice}
                />
              ))}
              {live ? (
                <div ref={liveRef} className="space-y-4">
                  <LiveBubble live={live} plain={page} />
                </div>
              ) : null}
            </>
          )}
          {error ? (
            <div role="alert" className="flex flex-wrap items-center gap-2 text-sm">
              {error.question && error.retry ? (
                <p className="text-muted-foreground w-full text-xs whitespace-pre-wrap">
                  {formatMessage(text.failedQuestion, { question: error.question })}
                </p>
              ) : null}
              <CircleAlert className="text-danger h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="text-danger">{error.message}</span>
              {error.retry ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    const retry = error.retry;
                    if (retry) send(retry, error.question ?? retry.message ?? "");
                  }}
                >
                  <RotateCcw className="h-4 w-4" aria-hidden="true" />
                  {text.retry}
                </Button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      <div
        className={
          page
            ? "mx-auto w-full max-w-3xl space-y-1.5 px-3 pt-2 pb-2 md:px-6 md:pb-0"
            : "border-border space-y-2 border-t p-3 sm:space-y-3 sm:p-4"
        }
      >
        {projectId ? (
          // На телефоне быстрые действия — одна строка с прокруткой вбок, а не три строки кнопок.
          <div className="-mx-3 flex gap-2 overflow-x-auto px-3 pb-1 sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 sm:pb-0">
            {quickActions.map((action) => (
              <Button
                key={action}
                size="sm"
                variant="secondary"
                className="shrink-0"
                disabled={busy || outOfMessages}
                onClick={() =>
                  send({ project_id: projectId, quick_action: action }, text.quick[action])
                }
              >
                {text.quick[action]}
              </Button>
            ))}
          </div>
        ) : null}
        <form
          onSubmit={submit}
          className={cn(
            "flex items-end gap-2",
            // Как в ChatGPT: поле и кнопка в одной скруглённой рамке.
            page &&
              "border-input bg-card focus-within:ring-ring rounded-2xl border p-1.5 focus-within:ring-2",
          )}
        >
          <label className="sr-only" htmlFor={`coach-input-${projectId ?? "general"}`}>
            {projectId ? text.placeholder : text.placeholderGeneral}
          </label>
          <textarea
            ref={inputRef}
            id={`coach-input-${projectId ?? "general"}`}
            value={draft}
            maxLength={MESSAGE_MAX_CHARS}
            rows={1}
            disabled={outOfMessages}
            placeholder={
              outOfMessages
                ? text.limitReached
                : projectId
                  ? text.placeholder
                  : text.placeholderGeneral
            }
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            className={cn(
              "max-h-40 min-h-11 flex-1 resize-none px-3 py-2.5 text-base focus-visible:outline-none disabled:opacity-60 sm:text-sm",
              page
                ? "bg-transparent"
                : "rounded-control border-input bg-background focus-visible:ring-ring border focus-visible:ring-2",
            )}
          />
          {busy ? (
            <Button
              size="icon"
              variant="secondary"
              aria-label={text.stop}
              title={text.stop}
              onClick={() => abortRef.current?.abort()}
            >
              <Square className="h-4 w-4" aria-hidden="true" />
            </Button>
          ) : (
            <Button
              type="submit"
              size="icon"
              aria-label={text.send}
              title={text.send}
              disabled={!draft.trim() || outOfMessages}
            >
              <Send className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
        </form>
        <ChatFooter
          projectId={projectId}
          conversation={conversation.data}
          longDialog={longDialog}
          disabled={busy}
        />
      </div>
    </div>
  );
}

function ChatFooter({
  projectId,
  conversation,
  longDialog,
  disabled,
}: {
  projectId: string | null;
  conversation: Conversation | undefined;
  longDialog: boolean;
  disabled: boolean;
}) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const clear = useMutation({
    mutationFn: async () => {
      const result = await clearConversation(await requireToken(), projectId);
      if (!result.ok) throw new Error(result.message);
    },
    onSuccess: () => {
      setConfirming(false);
      void queryClient.invalidateQueries({ queryKey: conversationKey(projectId) });
    },
  });
  const usage = conversation?.usage;
  const percentLeft = usage
    ? Math.max(0, Math.round((1 - usage.conversation_tokens / usage.conversation_limit) * 100))
    : 100;

  const resets = usage ? resetDate.format(new Date(usage.resets_at)) : "";
  const outOfMessages = usage !== undefined && !usage.unlimited && usage.left <= 0;
  const counter =
    usage && !(usage.unlimited && !showDevBadges())
      ? usage.unlimited
        ? formatMessage(text.limitsOff, { used: usage.used })
        : outOfMessages
          ? formatMessage(text.limitReached, { date: resets })
          : formatMessage(text.used, { used: usage.used, limit: usage.limit, date: resets })
      : null;
  const canClear = conversation !== undefined && conversation.items.length > 0;

  // Компактно: счётчик и «Новый диалог» одной строкой, подпись — мелко под ними.
  return (
    <div className="text-muted-foreground space-y-1 text-xs">
      {confirming && canClear ? (
        <div className="flex flex-wrap items-center gap-2">
          <span>{text.newDialogConfirm}</span>
          <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
            {messages.common.cancel}
          </Button>
          <Button
            size="sm"
            variant="secondary"
            className="text-danger"
            loading={clear.isPending}
            onClick={() => clear.mutate()}
          >
            {text.newDialogDo}
          </Button>
          {clear.isError ? (
            <span role="alert" className="text-danger w-full">
              {clear.error.message}
            </span>
          ) : null}
        </div>
      ) : counter || canClear ? (
        <div className="flex flex-wrap items-center justify-between gap-x-3">
          {counter ? (
            <span data-testid="coach-usage" role={outOfMessages ? "status" : undefined}>
              {counter}
            </span>
          ) : (
            <span />
          )}
          {canClear ? (
            <button
              type="button"
              disabled={disabled}
              className="text-primary inline-flex min-h-10 cursor-pointer items-center underline-offset-2 hover:underline disabled:opacity-50 md:min-h-0"
              onClick={() => setConfirming(true)}
            >
              {text.newDialog}
            </button>
          ) : null}
        </div>
      ) : null}
      {outOfMessages ? <PayLink className="mt-1" /> : null}
      {longDialog ? (
        <p className="text-warning">{formatMessage(text.longDialog, { percent: percentLeft })}</p>
      ) : null}
      <p className="text-[11px] leading-snug sm:text-xs">{text.note}</p>
    </div>
  );
}

/** Ответ тренера: на телефоне во всю ширину, крупнее и с межстрочным интервалом — длинный
 * разбор читается как текст, а не как узкая колонка. */
const ANSWER_BUBBLE =
  "bg-muted rounded-card px-4 py-3 text-[15px] leading-relaxed whitespace-pre-wrap sm:px-3 sm:py-2 sm:text-sm sm:leading-normal";

/** Ответ на странице «Тренер»: обычный текст во всю ширину колонки, без подложки. */
const ANSWER_PLAIN = "text-[15px] leading-relaxed whitespace-pre-wrap md:text-base";

function MessageBubble({
  plain = false,
  message,
  projectKey,
  onSeek,
  onAdvice,
}: {
  plain?: boolean;
  message: ChatMessage;
  projectKey: readonly string[];
  onSeek?: (seconds: number) => void;
  onAdvice?: (adviceId: string) => void;
}) {
  const meta = readMeta(message.meta);
  // Только что пришедший ответ — выделения прорисовываются; история — сразу целиком.
  const [animate] = useState(() => isFreshAnswer(message.id));
  if (message.role === "user") {
    return (
      <div className="animate-rise-in flex justify-end">
        <p className="bg-primary text-primary-foreground rounded-card max-w-[85%] px-3 py-2 text-sm whitespace-pre-wrap">
          <span className="sr-only">{text.you}: </span>
          {message.content}
        </p>
      </div>
    );
  }
  const cards = meta.actions.filter(isActionCard);
  return (
    <div className={cn("animate-rise-in space-y-2", !plain && "sm:max-w-[92%]")}>
      <div className={plain ? ANSWER_PLAIN : ANSWER_BUBBLE}>
        <span className="sr-only">{text.coach}: </span>
        <RichText
          content={message.content}
          timecodes={meta.timecodes}
          adviceIds={meta.adviceIds}
          onSeek={onSeek}
          onAdvice={onAdvice}
          animate={animate}
        />
      </div>
      {meta.replaced ? <p className="text-muted-foreground text-xs">{text.replaced}</p> : null}
      {meta.liteModel ? (
        <p className="text-muted-foreground text-[11px] leading-snug">{text.liteModel}</p>
      ) : null}
      {cards.map((card) => (
        <ActionCardView key={card.id} card={card} projectKey={projectKey} />
      ))}
    </div>
  );
}

function LiveBubble({ live, plain = false }: { live: LiveAnswer; plain?: boolean }) {
  const status = live.retracting
    ? text.retracting
    : live.rewriting
      ? text.rewriting
      : (live.tool ??
        (live.text ? null : live.kind === "greeting" ? text.greetingWriting : text.thinking));
  return (
    <>
      {live.userText ? (
        <div className="animate-rise-in flex justify-end">
          <p className="bg-primary text-primary-foreground rounded-card max-w-[85%] px-3 py-2 text-sm whitespace-pre-wrap opacity-80">
            {live.userText}
          </p>
        </div>
      ) : null}
      <div className={cn("animate-fade-in space-y-2", !plain && "sm:max-w-[92%]")}>
        {live.text ? (
          <div className={plain ? ANSWER_PLAIN : ANSWER_BUBBLE}>
            {/* Метки выделений во время потока не показываются: линии — в готовом ответе. */}
            {stripHighlights(live.text)}
            {/* Ответ ещё пишется: точки в конце текста. */}
            {!status ? (
              <span className="sr-only" role="status">
                {text.typing}
              </span>
            ) : null}
            {!status ? <TypingDots className="ml-1 inline-flex align-middle" /> : null}
          </div>
        ) : null}
        {status ? (
          <div
            role="status"
            aria-live="polite"
            className="bg-muted rounded-card text-muted-foreground inline-flex items-center gap-2.5 px-3 py-2 text-xs"
          >
            {live.text ? (
              <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <TypingDots />
            )}
            {status}
          </div>
        ) : null}
      </div>
    </>
  );
}

/** «Продюсер печатает»: три точки мерцают по очереди (при «меньше движения» — тоже мерцание,
 * без движения). */
function TypingDots({ className }: { className?: string }) {
  return (
    <span aria-hidden="true" className={cn("inline-flex items-center gap-1", className)}>
      {[0, 160, 320].map((delay) => (
        <span
          key={delay}
          className="bg-primary h-1.5 w-1.5 animate-pulse rounded-full"
          style={{ animationDelay: `${delay}ms` }}
        />
      ))}
    </span>
  );
}

const HIGHLIGHT_CLASS = {
  marker: "hl hl-marker",
  gradient: "hl hl-gradient",
  accent: "hl hl-accent",
} as const;

/** Ответ тренера: выделения (==фраза==) — React-элементами поверх обычного текста, внутри них
 * тайм-коды и ссылки на советы работают как везде. HTML из ответа не вставляется. */
function RichText({
  animate = false,
  ...props
}: {
  content: string;
  timecodes: number[];
  adviceIds: string[];
  onSeek?: (seconds: number) => void;
  onAdvice?: (adviceId: string) => void;
  animate?: boolean;
}) {
  return (
    <>
      {parseHighlights(props.content).map((part, index) =>
        part.kind === "plain" ? (
          <Segments key={index} {...props} content={part.text} />
        ) : (
          <span
            key={index}
            data-highlight={part.style}
            className={cn(HIGHLIGHT_CLASS[part.style], animate && "hl-draw")}
            style={animate ? staggerStyle(part.index) : undefined}
          >
            <Segments {...props} content={part.text} />
          </span>
        ),
      )}
    </>
  );
}

function Segments({
  content,
  timecodes,
  adviceIds,
  onSeek,
  onAdvice,
}: {
  content: string;
  timecodes: number[];
  adviceIds: string[];
  onSeek?: (seconds: number) => void;
  onAdvice?: (adviceId: string) => void;
}) {
  const segments = segmentMessage(content, onSeek ? timecodes : [], adviceIds);
  return (
    <>
      {segments.map((segment, index) => {
        if (segment.kind === "text") {
          return <span key={index}>{segment.text}</span>;
        }
        if (segment.kind === "timecode") {
          return (
            <button
              key={index}
              type="button"
              className="text-primary cursor-pointer font-medium underline-offset-2 hover:underline"
              aria-label={formatMessage(text.seekTo, { time: formatTimecode(segment.seconds) })}
              onClick={() => onSeek?.(segment.seconds)}
            >
              {segment.text}
            </button>
          );
        }
        return onAdvice ? (
          <button
            key={index}
            type="button"
            className="text-primary hover:bg-muted inline-flex cursor-pointer items-center rounded-sm px-0.5 align-[-2px]"
            onClick={() => onAdvice(segment.adviceId)}
            aria-label={text.adviceLink}
            title={text.adviceLink}
          >
            <Lightbulb className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        ) : (
          <span
            key={index}
            className="text-muted-foreground inline-flex items-center px-0.5 align-[-2px]"
            role="img"
            aria-label={text.adviceLink}
            title={text.adviceLink}
          >
            <Lightbulb className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        );
      })}
    </>
  );
}

function logResultText(card: ActionCard): string {
  const parts = [
    card.views_48h !== null && card.views_48h !== undefined
      ? formatMessage(text.action.logResultViews48, { views: formatViews(card.views_48h) ?? "" })
      : null,
    card.views_7d !== null && card.views_7d !== undefined
      ? formatMessage(text.action.logResultViews7, { views: formatViews(card.views_7d) ?? "" })
      : null,
  ].filter((part): part is string => part !== null);
  return formatMessage(text.action.logResultText, {
    platform: card.platform ? messages.results.platforms[card.platform] : "",
    version: card.version_number ?? "",
    views: parts.join(", "),
  });
}

function ActionCardView({ card, projectKey }: { card: ActionCard; projectKey: readonly string[] }) {
  const queryClient = useQueryClient();
  const decide = useMutation({
    mutationFn: async (decision: "confirm" | "decline") => {
      const result = await decideAction(await requireToken(), card.id, decision);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: projectKey });
      void queryClient.invalidateQueries({ queryKey: [PROJECT_STATUS_QUERY_KEY, card.project_id] });
    },
  });
  const status = decide.data?.status ?? card.status;
  return (
    <div className="surface p-3 text-sm">
      <p className="font-medium">
        {card.kind === "log_result" ? text.action.logResultTitle : text.action.recheckTitle}
      </p>
      <p className="text-muted-foreground mt-1 text-xs">
        {card.kind === "log_result" ? logResultText(card) : text.action.recheckText}
      </p>
      {status === "pending" ? (
        <div className="mt-3 flex gap-2">
          <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate("confirm")}>
            {text.action.confirm}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={decide.isPending}
            onClick={() => decide.mutate("decline")}
          >
            {text.action.decline}
          </Button>
        </div>
      ) : (
        <p className="mt-2 text-xs">
          {status === "confirmed"
            ? card.kind === "log_result"
              ? text.action.logResultConfirmed
              : text.action.confirmed
            : status === "declined"
              ? text.action.declined
              : text.action.expired}
        </p>
      )}
      {decide.isError ? (
        <p role="alert" className="text-danger mt-2 text-xs">
          {formatMessage(text.action.error, { message: decide.error.message })}
        </p>
      ) : null}
    </div>
  );
}

/** Пустой общий чат: приветствие и карточки с быстрыми вопросами (нажатие сразу отправляет). */
function CoachWelcome({
  disabled,
  onPick,
}: {
  disabled: boolean;
  onPick: (prompt: string) => void;
}) {
  return (
    <div className="flex flex-col items-center py-6 text-center">
      <div className="cta animate-rise-in flex h-16 w-16 items-center justify-center rounded-2xl shadow-[0_0_0_8px_var(--primary-soft),0_16px_40px_-8px_var(--glow-ai)]">
        <Sparkles className="h-7 w-7" aria-hidden="true" />
      </div>
      <h2 className="animate-rise-in mt-5 text-xl font-semibold tracking-tight">
        {text.welcome.title}
      </h2>
      <p className="text-muted-foreground animate-rise-in mt-2 max-w-md text-sm">
        {text.welcome.subtitle}
      </p>
      <StaggerGroup className="mt-6 grid w-full max-w-xl gap-3 sm:grid-cols-2">
        {text.welcome.prompts.map((prompt) => (
          <StaggerGroupItem key={prompt}>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onPick(prompt)}
              className="surface surface-glow group/prompt focus-visible:ring-ring flex h-full w-full cursor-pointer items-start gap-2 p-4 text-left text-sm transition-transform duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50"
            >
              <MessageCircle
                className="text-primary mt-0.5 h-4 w-4 shrink-0 transition-transform duration-200 group-hover/prompt:scale-110"
                aria-hidden="true"
              />
              {prompt}
            </button>
          </StaggerGroupItem>
        ))}
      </StaggerGroup>
    </div>
  );
}
