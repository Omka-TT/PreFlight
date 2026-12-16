import { describe, expect, it, vi } from "vitest";

import { readNdjson, STREAM_TIMEOUT, streamChat, type AgentEvent } from "@/lib/agent-stream";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

describe("поток ответа тренера", () => {
  it("собирает события из строк, разрезанных на куски", async () => {
    const events: AgentEvent[] = [];
    await readNdjson(
      streamOf([
        '{"type":"start","run_id":"r1"}\n{"type":"te',
        'xt","delta":"При"}\n{"type":"text","delta":"вет"}\n',
        '{"type":"done","message":{"id":"m","role":"assistant","content":"Привет","meta":{},"created_at":null},"usage":{"used":1,"limit":10,"left":9,"window":"month","resets_at":"2027-01-01T00:00:00Z"}}',
      ]),
      (event) => events.push(event),
    );

    expect(events.map((event) => event.type)).toEqual(["start", "text", "text", "done"]);
    const text = events.filter((event) => event.type === "text").map((event) => event.delta);
    expect(text.join("")).toBe("Привет");
  });

  it("пропускает пустые строки, мусор и неизвестные события", async () => {
    const events: AgentEvent[] = [];
    await readNdjson(
      streamOf(["\n", "не json\n", '{"type":"secret"}\n', '{"type":"retract"}\n']),
      (event) => events.push(event),
    );
    expect(events).toEqual([{ type: "retract" }]);
  });

  it("принимает переписывание ответа после обрыва и замену текста", async () => {
    const events: AgentEvent[] = [];
    await readNdjson(
      streamOf([
        '{"type":"text","delta":"в кадре полностью отсут"}\n',
        '{"type":"rewriting"}\n',
        '{"type":"replace","text":"Полный ответ."}\n',
      ]),
      (event) => events.push(event),
    );
    expect(events.map((event) => event.type)).toEqual(["text", "rewriting", "replace"]);
    expect(events[2]).toEqual({ type: "replace", text: "Полный ответ." });
  });

  it("отправляет токен в заголовке и отдаёт текст ошибки лимита", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ detail: "Сообщения тренеру на сегодня закончились" }), {
        status: 429,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const result = await streamChat(
      "token-1",
      { project_id: null, message: "Привет" },
      { onEvent: () => undefined, fetchImpl },
    );

    expect(result).toEqual({
      ok: false,
      status: 429,
      message: "Сообщения тренеру на сегодня закончились",
    });
    const init = fetchImpl.mock.calls[0]?.[1];
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer token-1");
    expect(init?.method).toBe("POST");
  });

  it("молчащий поток обрывается сторожем: ошибка вместо вечного ожидания", async () => {
    // Сервер прислал первое событие и замолчал (оборвалась связь).
    const encoder = new TextEncoder();
    const silent = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('{"type":"start","run_id":"r"}\n'));
      },
    });
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(
      (_url, init) =>
        new Promise((resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          );
          resolve(new Response(silent, { status: 200 }));
        }),
    );
    const events: AgentEvent[] = [];
    const result = await streamChat(
      "token",
      { project_id: null, message: "Привет" },
      { onEvent: (event) => events.push(event), fetchImpl, idleMs: 30 },
    );
    expect(events.map((event) => event.type)).toEqual(["start"]);
    expect(result).toEqual({ ok: false, status: null, message: STREAM_TIMEOUT });
  });

  it("отмена пользователем — не ошибка сети", async () => {
    const controller = new AbortController();
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          );
        }),
    );
    const pending = streamChat(
      "token",
      { project_id: null, message: "Привет" },
      { onEvent: () => undefined, fetchImpl, signal: controller.signal },
    );
    controller.abort();
    expect(await pending).toEqual({ ok: false, status: null, message: "aborted" });
  });
});
