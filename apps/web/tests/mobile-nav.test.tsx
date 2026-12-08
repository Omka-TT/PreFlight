/** Нижнее меню телефона: главные разделы на панели, остальные — под «Ещё» (360 px). */
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/settings" }));

describe("нижнее меню", () => {
  it("на панели не больше пяти пунктов, «Ещё» подсвечен на странице из него", async () => {
    const { MobileNav, MOBILE_PRIMARY } = await import("@/components/shell/mobile-nav");
    const html = renderToStaticMarkup(<MobileNav />);

    expect(MOBILE_PRIMARY.length + 1).toBeLessThanOrEqual(5);
    expect(html.match(/<a /g)?.length).toBe(MOBILE_PRIMARY.length);
    expect(html).toContain("Ещё");
    expect(html).toContain('aria-expanded="false"');
    // Страница «Настройки» — в «Ещё»: кнопка подсвечена.
    expect(html).toMatch(/aria-expanded="false"[^>]*class="[^"]*text-primary/);
    expect(html).toContain("safe-area-inset-bottom");
  });
});
