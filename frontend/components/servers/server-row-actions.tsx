"use client";

import {
  Ban,
  Check,
  ExternalLink,
  MoreHorizontal,
  RefreshCw,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useRevalidateServer, useReviewServer } from "@/lib/api/hooks";
import type { DiscordServer } from "@/lib/api/types";

/**
 * Per-row actions (design architecture.txt section 24).
 *
 * "Open Invite" opens the invite in a new tab and never joins the server on the
 * operator's behalf (use case UC-34).
 */
export function ServerRowActions({ server }: { readonly server: DiscordServer }) {
  const review = useReviewServer();
  const revalidate = useRevalidateServer();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${server.name}`}>
          <MoreHorizontal />
        </Button>
      </DropdownMenuTrigger>

      <DropdownMenuContent align="end" className="w-48">
        {server.primary_invite_url ? (
          <DropdownMenuItem asChild>
            <a
              href={server.primary_invite_url}
              target="_blank"
              rel="noopener noreferrer nofollow"
            >
              <ExternalLink />
              Open invite
            </a>
          </DropdownMenuItem>
        ) : null}

        <DropdownMenuItem
          onSelect={() => revalidate.mutate(server.id)}
          disabled={revalidate.isPending}
        >
          <RefreshCw />
          {revalidate.isPending ? "Revalidating…" : "Revalidate invite"}
        </DropdownMenuItem>

        <DropdownMenuSeparator />

        <DropdownMenuItem
          onSelect={() => review.mutate({ id: server.id, review: "relevant" })}
        >
          <Check />
          Mark relevant
        </DropdownMenuItem>
        <DropdownMenuItem
          onSelect={() => review.mutate({ id: server.id, review: "irrelevant" })}
        >
          <X />
          Mark irrelevant
        </DropdownMenuItem>
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => review.mutate({ id: server.id, review: "blocked" })}
        >
          <Ban />
          Block server
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
