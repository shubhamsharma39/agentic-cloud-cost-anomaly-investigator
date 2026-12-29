import "server-only";

import { cookies, headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import type { Permission, User } from "./types";

export const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

/** Calls the API as the person who asked for the page. */
async function call(path: string): Promise<Response> {
  return fetch(`${BACKEND_URL}${path}`, { cache: "no-store", headers: { cookie: (await cookies()).toString() } });
}

async function goToSignIn(): Promise<never> {
  const here = (await headers()).get("x-path") ?? "/";
  redirect(`/sign-in?next=${encodeURIComponent(here)}`);
}

/** Read from the API during server rendering. A missing record shows the 404 page. */
export async function get<T>(path: string, params: Record<string, string | undefined> = {}): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
  const response = await call(`${path}${query.size ? `?${query}` : ""}`);
  if (response.status === 401) return goToSignIn();
  if (response.status === 403) redirect("/no-access");
  if (response.status === 404) notFound();
  if (!response.ok) throw new Error(`The API answered ${response.status} for ${path}`);
  return response.json() as Promise<T>;
}

/** Whoever is signed in, asked once per page. */
export const currentUser = cache(async (): Promise<User | null> => {
  const response = await call("/api/auth/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new Error(`The API answered ${response.status} for the session`);
  return response.json() as Promise<User>;
});

/** Every page starts with this. The API checks again, so this only decides what to show. */
export async function allow(permission: Permission): Promise<User> {
  const user = (await currentUser()) ?? (await goToSignIn());
  if (!user.permissions.includes(permission)) redirect("/no-access");
  return user;
}
