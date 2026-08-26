"use client";

import { Check, Copy, ExternalLink } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { DiscordServer } from "@/lib/api/types";

/**
 * Writes text to the clipboard, working outside a secure context.
 *
 * navigator.clipboard is undefined over plain HTTP, and this application is
 * routinely reached that way on an IP address, so the deprecated execCommand
 * path is not a legacy-browser concession — it is the one that runs in the
 * deployment the operator actually uses.
 */
async function copyText(value: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch {
      // Permission refused or a non-secure context that still exposed the API;
      // fall through rather than reporting a copy that did not happen.
    }
  }

  const carrier = document.createElement("textarea");
  carrier.value = value;
  // Off-screen rather than hidden: a display:none element cannot be selected.
  carrier.setAttribute("readonly", "");
  carrier.style.position = "fixed";
  carrier.style.top = "-1000px";
  carrier.style.opacity = "0";
  document.body.appendChild(carrier);

  try {
    carrier.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    carrier.remove();
  }
}

/**
 * The community's public invite URL, as its own column.
 *
 * This is the only URL that identifies a Discord community from outside it — a
 * guild id addresses nothing a browser can open — so "the server's URL" and
 * "its invite" are the same string, shown here without the scheme because the
 * https:// prefix is the same on every row and costs the width that the code
 * needs.
 *
 * Copying is the reason a URL wants a column of its own; opening it already has
 * a place in the row's action menu. The link is still a link, but the copy
 * button is what makes a list of these worth pasting somewhere else.
 */
export function ServerUrl({ server }: { readonly server: DiscordServer }) {
  const url = server.primary_invite_url;
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Without this, a copy on a row that then re-renders away leaves a timer
  // setting state on an unmounted component.
  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  if (!url) {
    return (
      <span
        className="text-foreground-muted"
        title="No public invite has been found for this community yet"
      >
        —
      </span>
    );
  }

  const shown = url.replace(/^https?:\/\//, "");

  const onCopy = async () => {
    if (!(await copyText(url))) return;
    setCopied(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="flex items-center gap-1">
      <a
        href={url}
        target="_blank"
        // nofollow for the same reason the rest of the application uses it: a
        // discovered invite is a third party's link, not an endorsement.
        rel="noopener noreferrer nofollow"
        title={url}
        className="hover:text-primary max-w-[22ch] truncate text-table underline-offset-2 hover:underline"
      >
        {shown}
      </a>
      <ExternalLink className="text-foreground-muted size-3 shrink-0" aria-hidden />
      <button
        type="button"
        onClick={onCopy}
        // The label states the outcome rather than the icon, so a screen reader
        // hears the confirmation a sighted operator gets from the tick.
        aria-label={copied ? `Copied ${url}` : `Copy the URL for ${server.name}`}
        className="text-foreground-muted hover:text-foreground hover:bg-surface-hover rounded-control p-1"
      >
        {copied ? (
          <Check className="text-success size-3.5" aria-hidden />
        ) : (
          <Copy className="size-3.5" aria-hidden />
        )}
      </button>
    </div>
  );
}
