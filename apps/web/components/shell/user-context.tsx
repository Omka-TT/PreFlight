"use client";

import { createContext, useContext, type ReactNode } from "react";

const UserIdContext = createContext<string | null>(null);

/** Передаёт идентификатор вошедшего пользователя клиентским компонентам закрытой части. */
export function UserProvider({ userId, children }: { userId: string; children: ReactNode }) {
  return <UserIdContext.Provider value={userId}>{children}</UserIdContext.Provider>;
}

export function useUserId(): string {
  const userId = useContext(UserIdContext);
  if (userId === null) {
    throw new Error("useUserId используется вне UserProvider");
  }
  return userId;
}
