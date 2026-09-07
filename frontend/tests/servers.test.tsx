/**
 * The server table, its filters, and its export control.
 *
 * The table is where an operator spends their time, so these cover the things
 * that would quietly mislead: a filter that does not narrow, a count that does
 * not match, an absent member count rendered as zero.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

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
    join_status: "none",
    invite_status: "valid",
    primary_invite_url: "https://discord.gg/abc123",
    occupations: ["Warehouse Worker"],
    found_for: ["Warehouse Worker"],
    occupations_assigned_by: "keyword",
    industry: "Logistics",
    primary_source: "reddit",
    first_discovered_at: "2026-08-01T00:00:00Z",
    last_seen_at: "2026-08-20T00:00:00Z",
    last_validated_at: "2026-08-20T00:00:00Z",
    ...overrides,
  };
}

// jsdom exposes navigator.clipboard through a getter, so it can only be
// replaced by redefining the property. The original is put back after each
// test: leaving it stubbed would make a later test's result depend on the
// order the file happened to run in.
const realClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
const realExecCommand = Object.getOwnPropertyDescriptor(document, "execCommand");

function stubClipboard(value: unknown) {
  Object.defineProperty(navigator, "clipboard", {
    value,
    configurable: true,
    writable: true,
  });
}

afterEach(() => {
  if (realClipboard) {
    Object.defineProperty(navigator, "clipboard", realClipboard);
  } else {
    Reflect.deleteProperty(navigator, "clipboard");
  }
  if (realExecCommand) {
    Object.defineProperty(document, "execCommand", realExecCommand);
  } else {
    Reflect.deleteProperty(document, "execCommand");
  }
});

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

  it("names the search that found a community nothing has vouched for", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": page([
          server({ occupations: [], found_for: ["Warehouse Worker"] }),
        ]),
      }),
    );

    renderWithProviders(<ServerTable />);

    // Only a minority are ever judged relevant, so showing judgements alone
    // left almost every cell empty. This states where the row came from.
    const badge = await screen.findByTitle(/Found by a search for/);
    expect(badge).toHaveTextContent("Warehouse Worker");
    // Drawn differently, because it is not a claim about what the community is.
    expect(badge.className).toContain("border-dashed");
  });

  it("marks a judged occupation as settled, not as provenance", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": page([
          server({
            occupations: ["Nursing Assistant"],
            found_for: ["Warehouse Worker"],
    occupations_assigned_by: "keyword",
          }),
        ]),
      }),
    );

    renderWithProviders(<ServerTable />);

    // A judgement outranks the search that happened to surface it.
    const badge = await screen.findByTitle(/Matched the keywords for/);
    expect(badge).toHaveTextContent("Nursing Assistant");
    expect(badge.className).not.toContain("border-dashed");
    expect(screen.queryByText("Warehouse Worker")).not.toBeInTheDocument();
  });

  it("does not present a keyword match as a model's judgement", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": page([
          server({
            name: "Vibrance eSports",
            occupations: ["Restaurant Server"],
            occupations_assigned_by: "keyword",
          }),
        ]),
      }),
    );

    renderWithProviders(<ServerTable />);

    // The word "waiter" appearing in an esports server is a word match, and
    // saying so is the difference between a label and a claim.
    const badge = await screen.findByTitle(
      "Matched the keywords for Restaurant Server",
    );
    expect(badge).toHaveTextContent("Restaurant Server");
  });

  it("says so when the classifier is what decided", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": page([
          server({
            occupations: ["Warehouse Worker"],
            occupations_assigned_by: "ai",
          }),
        ]),
      }),
    );

    renderWithProviders(<ServerTable />);

    expect(
      await screen.findByTitle(/Judged relevant by the classifier/),
    ).toBeInTheDocument();
  });

  it("shows a dash only when nothing at all is known", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": page([server({ occupations: [], found_for: [] })]),
      }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByText("Warehouse Workers United");

    expect(screen.queryByTitle(/Found by a search for/)).not.toBeInTheDocument();
  });

  it("starts every community at None", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);

    const control = await screen.findByRole("combobox", { name: /My state/ });
    expect(control).toHaveTextContent("None");
  });

  it("records the state from the table, without a detour", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );
    vi.mocked(api.patch).mockResolvedValue({ ...server(), join_status: "join" });

    renderWithProviders(<ServerTable />);

    await user.click(await screen.findByRole("combobox", { name: /My state/ }));
    await user.click(await screen.findByRole("option", { name: "Join" }));

    await waitFor(() =>
      expect(vi.mocked(api.patch)).toHaveBeenCalledWith("/api/servers/1", {
        join_status: "join",
      }),
    );
    // Not a relevance verdict: sending one would file a judgement the operator
    // never made, and blocking is reachable from the same table.
    expect(vi.mocked(api.patch).mock.calls[0][1]).not.toHaveProperty(
      "review_status",
    );
  });

  it("shows the new state before the request comes back", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );
    // Never settles, so what is on screen is the optimistic value alone.
    vi.mocked(api.patch).mockImplementation(() => pending() as Promise<never>);

    renderWithProviders(<ServerTable />);

    await user.click(await screen.findByRole("combobox", { name: /My state/ }));
    await user.click(await screen.findByRole("option", { name: "Bad" }));

    // A select that waits for a round trip before showing the new value reads
    // as broken when marking a run of fifty.
    await waitFor(() =>
      expect(
        screen.getByRole("combobox", { name: /My state/ }),
      ).toHaveTextContent("Bad"),
    );
  });

  it("puts the old state back when the request fails", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server({ join_status: "join" })]) }),
    );
    vi.mocked(api.patch).mockRejectedValue(new ApiError(500, "nope", "server_error"));

    renderWithProviders(<ServerTable />);

    await user.click(await screen.findByRole("combobox", { name: /My state/ }));
    await user.click(await screen.findByRole("option", { name: "Bad" }));

    // An optimistic value that survives a failure is a lie the operator acts on.
    await waitFor(() =>
      expect(
        screen.getByRole("combobox", { name: /My state/ }),
      ).toHaveTextContent("Join"),
    );
  });

  it("clips a long name instead of widening the column", async () => {
    const long = "Public Discord Servers tagged with Shipping | Discord Me";
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server({ name: long })]) }),
    );

    renderWithProviders(<ServerTable />);

    const name = await screen.findByRole("link", { name: long });
    // truncate needs something to overflow, and an auto-laid-out table gives a
    // column whatever its longest cell asks for. The cap is what makes it clip.
    expect(name.className).toContain("truncate");
    expect(name.closest("div")?.parentElement?.className).toMatch(/max-w-/);
    // What is clipped has to stay reachable, or the row is simply missing data.
    expect(name).toHaveAttribute("title", long);
  });

  it("shows the server URL in its own column, without the scheme", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);

    const link = await screen.findByRole("link", { name: "discord.gg/abc123" });
    // The scheme is the same on every row, so it costs width and says nothing.
    expect(link).toHaveAttribute("href", "https://discord.gg/abc123");
    expect(link).toHaveAttribute("target", "_blank");
    // A discovered invite is a third party's link, not an endorsement.
    expect(link.getAttribute("rel")).toContain("nofollow");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("keeps the invite under the name as well as in the column", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByText("Warehouse Workers United");

    // Twice on purpose: the subtitle is where the eye already is when scanning
    // names, and the column is what makes the URL copyable. One is a link, the
    // other is not, which is how they are told apart here.
    const shown = screen.getAllByText("discord.gg/abc123");
    expect(shown).toHaveLength(2);
    expect(shown.filter((node) => node.tagName === "A")).toHaveLength(1);
  });

  it("shows the permanent channels link when the guild id is known", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server({ guild_id: "812345678901234567" })]) }),
    );

    renderWithProviders(<ServerTable />);

    const permanent = await screen.findByRole("link", {
      name: "discord.com/channels/812345678901234567",
    });
    expect(permanent).toHaveAttribute(
      "href",
      "https://discord.com/channels/812345678901234567",
    );
    // It looks like a way in and is not, so the title has to say so.
    expect(permanent.getAttribute("title")).toContain("opens only for members");
  });

  it("omits the permanent link when no guild id has been resolved", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server({ guild_id: null })]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByRole("link", { name: "discord.gg/abc123" });

    // A guild id is only known once an invite has been resolved, so half a
    // fresh corpus has none. An empty channels link would go nowhere.
    expect(
      screen.queryByRole("link", { name: /discord\.com\/channels/ }),
    ).not.toBeInTheDocument();
  });

  it("copies the invite and the permanent link separately", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    stubClipboard({ writeText });
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server({ guild_id: "812345678901234567" })]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByRole("link", { name: "discord.gg/abc123" });

    await user.click(screen.getByRole("button", { name: /Copy the URL/ }));
    expect(writeText).toHaveBeenLastCalledWith("https://discord.gg/abc123");

    await user.click(screen.getByRole("button", { name: /Copy the permanent link/ }));
    expect(writeText).toHaveBeenLastCalledWith(
      "https://discord.com/channels/812345678901234567",
    );
  });

  it("copies the full URL, scheme included", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    stubClipboard({ writeText });
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByRole("link", { name: "discord.gg/abc123" });

    await user.click(screen.getByRole("button", { name: /Copy the URL/ }));

    // The shortened form is for reading; what is pasted has to be usable.
    expect(writeText).toHaveBeenCalledWith("https://discord.gg/abc123");
    expect(
      await screen.findByRole("button", { name: /^Copied/ }),
    ).toBeInTheDocument();
  });

  it("copies over plain HTTP, where there is no clipboard API", async () => {
    const user = userEvent.setup();
    // navigator.clipboard is undefined outside a secure context, which is how
    // this application is reached on an IP address.
    stubClipboard(undefined);
    const exec = vi.fn().mockReturnValue(true);
    Object.defineProperty(document, "execCommand", {
      value: exec,
      configurable: true,
      writable: true,
    });
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/servers": page([server()]) }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByRole("link", { name: "discord.gg/abc123" });

    await user.click(screen.getByRole("button", { name: /Copy the URL/ }));

    expect(exec).toHaveBeenCalledWith("copy");
    expect(
      await screen.findByRole("button", { name: /^Copied/ }),
    ).toBeInTheDocument();
  });

  it("says nothing was found rather than showing an empty link", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/servers": page([
          server({ primary_invite_url: null, invite_status: "unknown" }),
        ]),
      }),
    );

    renderWithProviders(<ServerTable />);
    await screen.findByText("Warehouse Workers United");

    expect(
      screen.queryByRole("button", { name: /Copy the URL/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /discord\.gg/ }),
    ).not.toBeInTheDocument();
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
