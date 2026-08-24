"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import { api, apiDownload, type Download } from "../client";
import { queryKeys } from "../query-client";
import type { ExportColumns, ExportFormat, ServerFilters } from "../types";

/** What an export will contain, so the page can say so before generating one. */
export function useExportColumns() {
  return useQuery({
    queryKey: queryKeys.exports.columns,
    queryFn: () => api.get<ExportColumns>("/api/exports/columns"),
    // The column set changes only when the backend is redeployed.
    staleTime: Infinity,
  });
}

export interface ExportRequest {
  readonly format: ExportFormat;
  /** Export exactly these communities; omit to export the filter instead. */
  readonly ids?: readonly number[];
  readonly filters?: ServerFilters;
}

/**
 * Hands the browser a file.
 *
 * An object URL is used rather than pointing the browser straight at the API:
 * a failed export answers with JSON, and a plain navigation would replace the
 * page with that JSON instead of showing the operator an error where they are.
 */
export function useExportServers() {
  return useMutation<Download, Error, ExportRequest>({
    mutationFn: async ({ format, ids, filters }) => {
      const download = await apiDownload("/api/exports/servers", {
        format,
        ...(ids ? { ids: [...ids] } : {}),
        ...stripPaging(filters),
      });

      save(download);
      return download;
    },
  });
}

/** Paging is a property of the screen, not of the export. */
function stripPaging(filters: ServerFilters | undefined) {
  if (!filters) return {};
  const rest: Record<string, unknown> = { ...filters };
  delete rest.page;
  delete rest.page_size;
  return rest;
}

function save({ blob, filename }: Download): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  // Released on the next tick: revoking synchronously can cancel the download
  // in some browsers before it has read the blob.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
