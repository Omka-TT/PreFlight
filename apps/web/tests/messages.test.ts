/**
 * Все обращения к словарю в коде есть в messages/ru.json: getMessages().a.b, messages.a.b
 * и псевдонимы вида `const text = messages.review` (затем text.x.y).
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import ru from "@/messages/ru.json";

const ROOT = join(__dirname, "..");
const DIRS = ["app", "components", "lib"];
// Методы и свойства строк и массивов в конце цепочки — не ключи словаря.
const TAIL = new Set(["map", "join", "length", "replace", "filter", "at", "find", "some"]);
// Имена, которые в файлах означают именно словарь (а не, например, errors из формы).
const ALIASES = new Set(["messages", "text", "reportText", "section", "copy"]);

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

function exists(path: string[]): boolean {
  let node: unknown = ru;
  for (const part of path) {
    if (typeof node !== "object" || node === null || !(part in node)) return false;
    node = (node as Record<string, unknown>)[part];
  }
  return true;
}

function missingIn(source: string): string[] {
  const aliases = new Map<string, string[]>();
  for (const match of source.matchAll(/const (\w+) = (getMessages\(\)|messages)((?:\.\w+)*);/g)) {
    const base = match[2] === "getMessages()" ? [] : (aliases.get("messages") ?? []);
    aliases.set(match[1] ?? "", [...base, ...(match[3] ?? "").split(".").filter(Boolean)]);
  }
  const missing: string[] = [];
  for (const [name, base] of aliases) {
    if (!ALIASES.has(name)) continue;
    if (!exists(base)) missing.push(base.join("."));
    const usage = new RegExp(`(?<![\\w.])${name}((?:\\.[A-Za-z_]\\w*)+)`, "g");
    for (const match of source.matchAll(usage)) {
      const path = [...base, ...(match[1] ?? "").split(".").filter(Boolean)];
      while (path.length > 0 && TAIL.has(path.at(-1) ?? "")) path.pop();
      if (!exists(path)) missing.push(path.join("."));
    }
  }
  for (const match of source.matchAll(/getMessages\(\)((?:\.[A-Za-z_]\w*)+)/g)) {
    const path = (match[1] ?? "").split(".").filter(Boolean);
    while (path.length > 0 && TAIL.has(path.at(-1) ?? "")) path.pop();
    if (!exists(path)) missing.push(path.join("."));
  }
  return missing;
}

describe("словарь интерфейса", () => {
  it("содержит все ключи, к которым обращается код", () => {
    const problems = DIRS.flatMap((dir) => files(join(ROOT, dir))).flatMap((file) =>
      missingIn(readFileSync(file, "utf-8")).map((key) => `${file.slice(ROOT.length)}: ${key}`),
    );
    expect(problems).toEqual([]);
  });
});
