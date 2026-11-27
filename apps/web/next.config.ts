import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Кружок «N» в углу закрывает блок минут; ошибки по-прежнему видны в окне разработки.
  devIndicators: false,
};

export default nextConfig;
