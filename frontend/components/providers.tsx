"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api/client";
import { createQueryClient } from "@/lib/api/query-client";
import { sessionQueryKey } from "@/lib/api/hooks/use-auth";

/**
 * Client-side providers.
 *
 * The QueryClient is created inside `useState` rather than at module scope so
 * each browser session — and each server render — gets its own cache instead of
 * sharing one across users.
 */
export function Providers({ children }: Readonly<{ children: React.ReactNode }>) {
  const router = useRouter();
  const pathname = usePathname();
  const [queryClient] = useState(createQueryClient);

  useEffect(() => {
    // A session can expire mid-visit. Without this, every panel on the page
    // independently renders "your session has expired" and the operator has to
    // work out what to do. Instead, the first 401 sends them to sign in once.
    const cache = queryClient.getQueryCache();

    cache.config.onError = (error) => {
      const expired = error instanceof ApiError && error.isAuthError;
      if (expired && pathname !== "/login") {
        queryClient.setQueryData(sessionQueryKey, null);
        router.replace("/login");
      }
    };

    return () => {
      cache.config.onError = undefined;
    };
  }, [queryClient, router, pathname]);

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
