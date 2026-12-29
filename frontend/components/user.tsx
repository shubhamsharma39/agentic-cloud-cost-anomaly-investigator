"use client";

import { createContext, use } from "react";

import type { Permission, User } from "@/lib/types";

const UserContext = createContext<User | null>(null);

export function UserProvider({ user, children }: { user: User | null; children: React.ReactNode }) {
  return <UserContext value={user}>{children}</UserContext>;
}

export const useUser = () => use(UserContext);

/** Whether to offer something. The API refuses it anyway if the answer here is wrong. */
export function useCan(permission: Permission): boolean {
  return useUser()?.permissions.includes(permission) ?? false;
}
