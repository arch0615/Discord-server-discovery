"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

import { createQueryClient } from "@/lib/api/query-client";

/**
 * Client-side providers.
 *
 * The QueryClient is created inside `useState` rather than at module scope so
 * each browser session — and each server render — gets its own cache instead of
 * sharing one across users.
 */
export function Providers({ children }: Readonly<{ children: React.ReactNode }>) {
  const [queryClient] = useState(createQueryClient);

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
