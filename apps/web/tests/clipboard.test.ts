import { afterEach, describe, expect, it, vi } from "vitest";

import { copyText } from "@/lib/clipboard";

describe("copyText", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("копирует через Clipboard API", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    expect(await copyText("PAY-7K2Q9M")).toBe(true);
    expect(writeText).toHaveBeenCalledWith("PAY-7K2Q9M");
  });

  it("без доступа к буферу — false, а не тихий успех и не падение", async () => {
    vi.stubGlobal("navigator", {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
    });
    expect(await copyText("PAY-7K2Q9M")).toBe(false);
  });
});
