"use client";

import * as React from "react";

/**
 * Reads the room token from the URL fragment (`#token=…`), keeps it in sessionStorage so a reload still
 * works, and strips it from the address bar. Fragments are never sent to servers, and stripping it keeps
 * the token out of browser history and off a projected screen. `?token=` is still read for old links,
 * and stripped the same way.
 */
export function useRoomToken(room: string | null): string | null {
  const [token, setToken] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!room) {
      setToken(null);
      return;
    }
    const key = `rta-token:${room}`;
    const url = new URL(window.location.href);
    const fromUrl =
      new URLSearchParams(url.hash.replace(/^#/, "")).get("token") || url.searchParams.get("token");
    let value = fromUrl;
    try {
      if (fromUrl) sessionStorage.setItem(key, fromUrl);
      else value = sessionStorage.getItem(key);
    } catch {
      // Storage blocked (private mode): the token lives in memory only.
    }
    if (fromUrl) {
      url.hash = "";
      url.searchParams.delete("token");
      window.history.replaceState(window.history.state, "", url.pathname + url.search);
    }
    setToken(value);
  }, [room]);

  return token;
}

/** The customer's token for a room, kept for the agent screen's "share with the customer" link (tab-scoped, never in a URL). */
export function saveCustomerToken(room: string, token: string): void {
  try {
    sessionStorage.setItem(`rta-customer-token:${room}`, token);
  } catch {
    /* storage blocked: the share link just isn't available */
  }
}

export function loadCustomerToken(room: string | null): string | null {
  if (!room) return null;
  try {
    return sessionStorage.getItem(`rta-customer-token:${room}`);
  } catch {
    return null;
  }
}
