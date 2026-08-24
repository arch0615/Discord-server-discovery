/**
 * The sources page and the export builder.
 *
 * Both answer "what can this deployment actually do right now", so their
 * failure mode is looking capable when they are not.
 */
import { describe, expect, it, vi } from "vitest";

import { ApiError, routes } from "./api-mock";
import { renderWithProviders, screen, userEvent, waitFor } from "./render";

vi.mock("@/lib/api/client", async () => {
  const actual =
    await vi.importActual<typeof import("@/lib/api/client")>(
      "@/lib/api/client",
    );
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
    apiDownload: vi.fn(),
  };
});

const { api, apiDownload } = await import("@/lib/api/client");
const { SourceHealthPanel } =
  await import("@/components/sources/source-health");
const { ExportBuilder } = await import("@/components/exports/export-builder");

const CATALOGUE = [
  {
    source_type: "search_engine",
    name: "brave",
    description: "A web search API. Paid and quota-limited.",
    searchable: true,
    configured: true,
    available: true,
    reason: null,
  },
  {
    source_type: "reddit",
    name: "reddit",
    description: "Public Reddit posts.",
    searchable: true,
    configured: false,
    available: false,
    reason: "Credentials are not configured.",
  },
  {
    source_type: "forum",
    name: "forum",
    description: "Community message boards.",
    searchable: false,
    configured: false,
    available: false,
    reason: "No adapter yet — this source cannot run a discovery query.",
  },
];

const HEALTH = [
  {
    name: "brave",
    source_type: "search_engine",
    status: "healthy",
    detail: "940 requests remaining today",
    checked_at: "2026-08-24T10:00:00Z",
  },
  {
    name: "reddit",
    source_type: "reddit",
    status: "disabled",
    detail: "No REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET configured",
    checked_at: "2026-08-24T10:00:00Z",
  },
];

describe("source health", () => {
  it("reports each adapter's live state", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/sources": CATALOGUE, "/api/sources/health": HEALTH }),
    );

    renderWithProviders(<SourceHealthPanel />);

    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText("Not configured")).toBeInTheDocument();
    expect(screen.getByText(/940 requests remaining/)).toBeInTheDocument();
  });

  it("separates what is unbuilt from what is unconfigured", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/sources": CATALOGUE, "/api/sources/health": HEALTH }),
    );

    renderWithProviders(<SourceHealthPanel />);

    // Unconfigured is fixable by an operator; unbuilt is not, and the page
    // must not imply otherwise.
    expect(await screen.findByText("Not yet available")).toBeInTheDocument();
    expect(screen.getByText("Forums")).toBeInTheDocument();
  });

  it("still lists the sources when the health check itself fails", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/sources": CATALOGUE,
        "/api/sources/health": new ApiError(500, "boom", "internal_error"),
      }),
    );

    renderWithProviders(<SourceHealthPanel />);

    // The catalogue is a configuration fact and does not depend on the probe.
    expect(await screen.findByText("Search API")).toBeInTheDocument();
    expect(screen.getByText(/Unable to load/i)).toBeInTheDocument();
  });

  it("asks again when refreshed", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/sources": CATALOGUE, "/api/sources/health": HEALTH }),
    );

    renderWithProviders(<SourceHealthPanel />);
    await screen.findByText("Healthy");

    const before = vi.mocked(api.get).mock.calls.length;
    await user.click(screen.getByRole("button", { name: /refresh/i }));

    await waitFor(() =>
      expect(vi.mocked(api.get).mock.calls.length).toBeGreaterThan(before),
    );
  });
});

describe("export builder", () => {
  const COLUMNS = {
    columns: ["id", "name", "relevance_score"],
    max_rows: 50000,
  };

  function builderRoutes(total: number) {
    return routes({
      "/api/exports/columns": COLUMNS,
      "/api/occupations": [],
      "/api/servers": { items: [], total, page: 1, page_size: 1, pages: 1 },
    });
  }

  it("says how many rows an export will contain before generating it", async () => {
    vi.mocked(api.get).mockImplementation(builderRoutes(137));

    renderWithProviders(<ExportBuilder />);

    expect(
      await screen.findByText(/137 communities match/),
    ).toBeInTheDocument();
  });

  it("names the columns the file will carry", async () => {
    vi.mocked(api.get).mockImplementation(builderRoutes(5));

    renderWithProviders(<ExportBuilder />);

    expect(await screen.findByText(/3 columns per row/)).toBeInTheDocument();
  });

  it("refuses an export that would be empty", async () => {
    vi.mocked(api.get).mockImplementation(builderRoutes(0));

    renderWithProviders(<ExportBuilder />);
    await screen.findByText(/0 communities match/);

    // A zero-row file downloads as a success and reads as "nothing found".
    expect(screen.getByRole("button", { name: /download/i })).toBeDisabled();
  });

  it("refuses an export above the row limit and says the limit", async () => {
    vi.mocked(api.get).mockImplementation(builderRoutes(80_000));

    renderWithProviders(<ExportBuilder />);

    expect(
      await screen.findByText(/above the 50,000 row limit/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /download/i })).toBeDisabled();
  });

  it("downloads the chosen format", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(builderRoutes(12));
    vi.mocked(apiDownload).mockResolvedValue({
      blob: new Blob(["{}"]),
      filename: "servers.json",
      rows: 12,
    });

    renderWithProviders(<ExportBuilder />);
    await screen.findByText(/12 communities match/);

    await user.click(screen.getByRole("button", { name: /^JSON/ }));
    await user.click(screen.getByRole("button", { name: /download json/i }));

    await waitFor(() =>
      expect(vi.mocked(apiDownload)).toHaveBeenCalledWith(
        "/api/exports/servers",
        expect.objectContaining({ format: "json" }),
      ),
    );
  });

  it("narrows the count when a filter changes", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(builderRoutes(12));

    renderWithProviders(<ExportBuilder />);
    await screen.findByText(/12 communities match/);

    const relevance = screen.getByLabelText(/minimum relevance/i);
    await user.clear(relevance);
    await user.type(relevance, "90");

    await waitFor(() => {
      const calls = vi
        .mocked(api.get)
        .mock.calls.filter((c) => c[0] === "/api/servers");
      expect(calls[calls.length - 1]?.[1]).toMatchObject({ min_relevance: 90 });
    });
  });
});
