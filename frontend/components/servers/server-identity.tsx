import Link from "next/link";

import type { DiscordServer } from "@/lib/api/types";

/**
 * Server identity cell (design architecture.txt section 20): a square icon,
 * the community name, and the invite or description beneath it.
 *
 * The invite also has a column of its own now, so it appears twice on a row
 * that has one. That is deliberate: this line is where an operator's eye
 * already goes when scanning names, and the column is what makes the URL
 * copyable. Removing it from here was tried and asked for back.
 *
 * The cell is width-capped. A table laid out automatically gives a column as
 * much room as its longest cell wants, and discovered names run to things like
 * "Public Discord Servers tagged with Shipping | Discord Me" — one of those
 * pushes every other column off the screen. The cap is what makes the truncate
 * below actually clip; without a bound there is nothing to overflow. Whatever
 * is hidden stays available as the element's title.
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
    <div className="flex min-w-0 max-w-[18rem] items-center gap-2.5 lg:max-w-[22rem]">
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
          title={server.name}
          className="hover:text-primary block truncate text-body font-medium"
        >
          {server.name}
        </Link>
        {secondary ? (
          <p className="text-foreground-muted truncate text-badge" title={secondary}>
            {secondary}
          </p>
        ) : null}
      </div>
    </div>
  );
}
