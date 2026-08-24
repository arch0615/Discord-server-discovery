/**
 * The server table, its filters, and its export control.
 *
 * The table is where an operator spends their time, so these cover the things
 * that would quietly mislead: a filter that does not narrow, a count that does
 * not match, an absent member count rendered as zero.
 */
import { describe, expect, it, vi } from "vitest";

import { ApiError, pending, routes } from "./api-mock";
import {
  renderWithProviders,
  screen,
  userEvent,
  waitFor,
  within,
} from "./render";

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
const { ServerTable } = await import("@/components/servers/server-table");
const { ExportMenu } = await import("@/components/exports/export-menu");

function server(overrides: Record<string, unknown> = {}) {
  return {
    id: 1,
    guild_id: "100",
    name: "Warehouse Workers United",
    description: "Night shift crew",
    icon_url: null,
    member_count: 4821,
    online_count: 310,
    language: "English",
    language_confidence: 0.9,
    country: "United States",
    country_confidence: 0.8,
    keyword_score: 70,
    ai_relevance_score: 88,
    ai_confidence: 0.9,
    relevance_score: 88,
    relevance_band: "strong",
    review_status: "unreviewed",
    invite_status: "valid",
    primary_invite_url: "https://discord.gg/abc123",
    occupations: ["Warehouse Worker"],
    industry: "Logistics",
    primary_source: "reddit",
    first_discovered_at: "2026-08-01T00:00:00Z",
    last_seen_at: "2026-08-20T00:00:00Z",
    last_validated_at: "2026-08-20T00:00:00Z",
    ...overrides,
  };
}

function page(items: unknown[], total = items.length) {
  return { items, total, page: 1, page_size: 50, pages: 1 };
}

describe("server table", () => {
  it("renders a community's row", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);

    expect(
      await screen.findByText("Warehouse Workers United"),
    ).toBeInTheDocument();
    expect(screen.getByText("Warehouse Worker")).toBeInTheDocument();
  });

  it("shows a skeleton while loading rather than an empty table", () => {
    vi.mocked(api.get).mockImplementation(() => pending() as Promise<unknown>);

    const { container } = renderWithProviders(<ServerTable />);

    // An empty table would read as "nothing found", which is a different fact.
    expect(
      container.querySelectorAll('[data-slot="skeleton"]').length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/No servers found/i)).not.toBeInTheDocument();
  });

  it("distinguishes finding nothing from failing to ask", async () => {
    vi.mocked(api.get).mockImplementation(routes({ "/api/servers": page([]) }));

    renderWithProviders(<ServerTable />);

    expect(await screen.findByText(/No servers found/i)).toBeInTheDocument();
    expect(screen.queryByText(/Unable to load/i)).not.toBeInTheDocument();
  });

  it("explains a failure and offers a retry", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": new ApiError(500, "boom", "internal_error") }),
    );

    renderWithProviders(<ServerTable />);

    expect(await screen.findByText(/Unable to load/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("shows an unknown member count as a dash, never as zero", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server({ member_count: null })]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByText("Warehouse Workers United");

    // "Not publicly available" and "zero members" are different facts.
    expect(screen.queryByText("0")).not.toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("narrows the request when a filter changes", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByText("Warehouse Workers United");

    await user.type(screen.getByPlaceholderText(/search servers/i), "forklift");

    await waitFor(() => {
      const calls = vi.mocked(api.get).mock.calls;
      const last = calls[calls.length - 1];
      expect(last?.[1]).toMatchObject({ search: "forklift" });
    });
  });

  it("returns to the first page when a filter changes", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()], 200) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByText("Warehouse Workers United");

    await user.type(screen.getByPlaceholderText(/search servers/i), "x");

    // Staying on page 7 of a narrower result set would show an empty table.
    await waitFor(() => {
      const calls = vi.mocked(api.get).mock.calls;
      expect(calls[calls.length - 1]?.[1]).toMatchObject({ page: 1 });
    });
  });

  it("reports the total, not just the rows on screen", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": {
          items: [server()],
          total: 137,
          page: 1,
          page_size: 50,
          pages: 3,
        },
      }),
    );

    renderWithProviders(<ServerTable />);

    expect(await screen.findByText(/137/)).toBeInTheDocument();
  });
});

describe("export menu", () => {
  const filters = { min_relevance: 60 };

  it("offers both scopes and both formats", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ExportMenu filters={filters} selected={[]} />);

    await user.click(screen.getByRole("button", { name: /export/i }));

    const menu = await screen.findByRole("menu");
    expect(within(menu).getAllByText("CSV")).toHaveLength(2);
    expect(within(menu).getAllByText("JSON")).toHaveLength(2);
  });

  it("disables the selection scope when nothing is selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ExportMenu filters={filters} selected={[]} />);

    await user.click(screen.getByRole("button", { name: /export/i }));

    const items = await screen.findAllByRole("menuitem");
    expect(items[0]).toHaveAttribute("data-disabled");
  });

  it("says how many rows are selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ExportMenu filters={filters} selected={[1, 2, 3]} />);

    await user.click(screen.getByRole("button", { name: /export/i }));

    expect(await screen.findByText(/3 selected/i)).toBeInTheDocument();
  });

  it("sends the selection when exporting a selection", async () => {
    const user = userEvent.setup();
    vi.mocked(apiDownload).mockResolvedValue({
      blob: new Blob(["id\n1\n"], { type: "text/csv" }),
      filename: "servers-20260824.csv",
      rows: 2,
    });

    renderWithProviders(<ExportMenu filters={filters} selected={[7, 8]} />);
    await user.click(screen.getByRole("button", { name: /export/i }));
    const items = await screen.findAllByRole("menuitem");
    await user.click(items[0]);

    await waitFor(() =>
      expect(vi.mocked(apiDownload)).toHaveBeenCalledWith(
        "/api/exports/servers",
        expect.objectContaining({ ids: [7, 8], format: "csv" }),
      ),
    );
  });

  it("drops paging from the filter, which belongs to the screen", async () => {
    const user = userEvent.setup();
    vi.mocked(apiDownload).mockResolvedValue({
      blob: new Blob([""]),
      filename: "servers.csv",
      rows: 0,
    });

    renderWithProviders(
      <ExportMenu
        filters={{ min_relevance: 60, page: 4, page_size: 25 }}
        selected={[]}
      />,
    );
    await user.click(screen.getByRole("button", { name: /export/i }));
    const items = await screen.findAllByRole("menuitem");
    // The second group is the filter scope, which is not disabled.
    await user.click(items[2]);

    await waitFor(() => {
      const query = vi.mocked(apiDownload).mock.calls[0]?.[1] as Record<
        string,
        unknown
      >;
      expect(query).not.toHaveProperty("page");
      expect(query).not.toHaveProperty("page_size");
      expect(query).toMatchObject({ min_relevance: 60 });
    });
  });

  it("surfaces the server's explanation when an export is refused", async () => {
    const user = userEvent.setup();
    vi.mocked(apiDownload).mockRejectedValue(
      new ApiError(409, "This export would contain 80,000 rows.", "conflict"),
    );

    renderWithProviders(<ExportMenu filters={filters} selected={[]} />);
    await user.click(screen.getByRole("button", { name: /export/i }));
    const items = await screen.findAllByRole("menuitem");
    await user.click(items[2]);

    expect(await screen.findByRole("alert")).toHaveTextContent(/80,000 rows/);
  });

  it("confirms how much was downloaded", async () => {
    const user = userEvent.setup();
    vi.mocked(apiDownload).mockResolvedValue({
      blob: new Blob([""]),
      filename: "servers.csv",
      rows: 42,
    });

    renderWithProviders(<ExportMenu filters={filters} selected={[]} />);
    await user.click(screen.getByRole("button", { name: /export/i }));
    const items = await screen.findAllByRole("menuitem");
    await user.click(items[2]);

    expect(await screen.findByRole("status")).toHaveTextContent(
      /42 rows downloaded/,
    );
  });
});
