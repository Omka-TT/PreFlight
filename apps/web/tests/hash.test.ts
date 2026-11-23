import { describe, expect, it } from "vitest";

import { sha256Hex } from "@/lib/hash";

describe("хеш файла в браузере", () => {
  it("совпадает с эталонным SHA-256", async () => {
    const data = new TextEncoder().encode("abc");
    expect(await sha256Hex(data.buffer as ArrayBuffer)).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
  });
});
