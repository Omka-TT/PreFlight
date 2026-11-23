/**
 * SHA-256 файла в браузере (Web Crypto). Нужен только для подсказки «этот файл уже
 * проверялся — бесплатно»: списание и кеш решает хеш, который бэкенд считает по самому файлу.
 */
export async function sha256Hex(data: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** null — Web Crypto недоступен (не HTTPS) или файл не прочитался: подсказки просто не будет. */
export async function sha256OfFile(file: Blob): Promise<string | null> {
  if (typeof crypto === "undefined" || !crypto.subtle) {
    return null;
  }
  try {
    return await sha256Hex(await file.arrayBuffer());
  } catch {
    return null;
  }
}
