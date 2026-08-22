import Link from "next/link";

import type { DiscordServer } from "@/lib/api/types";

/**
 * Server identity cell (design architecture.txt section 20): a square icon,
 * the community name, and the invite or description beneath it.
 *
 * Icons come from Discord's CDN as absolute URLs. A plain <img> is used rather
 * than next/image so a remote-host allowlist is not needed for every CDN the
 * data happens to contain; these are 32px thumbnails.
 */
export function ServerIdentity({ server }: { readonly server: DiscordServer }) {
  const secondary = server.primary_invite_url
    ? server.primary_invite_url.replace(/^https?:\/\//, "")
    : (server.description ?? "");

  return (
    <div className="flex min-w-0 items-center gap-2.5">
      {server.icon_url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={server.icon_url}
          alt=""
          width={32}
          height={32}
          loading="lazy"
          className="size-8 shrink-0 rounded-lg object-cover"
        />
      ) : (
        <span
          aria-hidden="true"
          className="bg-surface-elevated text-foreground-secondary flex size-8 shrink-0 items-center justify-center rounded-lg text-table font-medium"
        >
          {server.name.charAt(0).toUpperCase()}
        </span>
      )}

      <div className="min-w-0">
        <Link
          href={`/servers/${server.id}`}
          className="hover:text-primary block truncate text-body font-medium"
        >
          {server.name}
        </Link>
        {secondary ? (
          <p className="text-foreground-muted truncate text-badge">{secondary}</p>
        ) : null}
      </div>
    </div>
  );
}
