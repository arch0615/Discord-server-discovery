/**
 * The discovery launch form and the job progress view.
 *
 * A discovery run spends real money on search requests, so the form's job is to
 * make what will happen unambiguous before it happens — and to refuse a launch
 * that cannot work rather than starting one that will fail.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, pending, routes } from "./api-mock";
import { renderWithProviders, screen, userEvent, waitFor } from "./render";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/discovery",
}));

vi.mock("@/lib/api/client", async () => {
  const actual =
    await vi.importActual<typeof import("@/lib/api/client")>(
      "@/lib/api/client",
    );
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});

// The router mock is created once at module scope, so restoreMocks does not
// reach it — a call recorded by one test would otherwise be seen by the next.
beforeEach(() => {
  push.mockClear();
});

const { api } = await import("@/lib/api/client");
const { DiscoveryForm } = await import("@/components/discovery/discovery-form");
const { JobProgress } = await import("@/components/discovery/job-progress");

const OCCUPATIONS = [
  { id: 1, name: "Warehouse Worker", category: "Logistics", active: true },
  { id: 2, name: "Nursing Assistant", category: "Healthcare", active: true },
];

const SOURCES = [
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
    reason: "No adapter yet.",
  },
];

const JOB = {
  id: 7,
  status: "running",
  occupation_id: 1,
  occupation_name: "Warehouse Worker",
  country: null,
  language: null,
  sources: ["search_engine"],
  started_at: "2026-08-24T10:00:00Z",
  completed_at: null,
  queries_total: 10,
  queries_processed: 4,
  search_results: 80,
  pages_crawled: 60,
  invites_found: 12,
  unique_servers: 9,
  relevant_servers: 5,
  duplicates_skipped: 3,
  errors: 0,
  progress: 40,
  is_terminal: false,
};

function formRoutes(extra: Record<string, unknown> = {}) {
  return routes({
    "/api/occupations": OCCUPATIONS,
    "/api/sources": SOURCES,
    ...extra,
  });
}

describe("discovery form", () => {
  it("refuses to launch until a target is chosen", async () => {
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    expect(
      screen.getByRole("button", { name: /start discovery/i }),
    ).toBeDisabled();
  });

  it("offers only the occupations that are active", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    await user.click(screen.getByRole("combobox", { name: /occupation/i }));

    expect(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    ).toBeInTheDocument();
    // active_only is what the hook must ask for; the server does the filtering.
    expect(vi.mocked(api.get)).toHaveBeenCalledWith(
      "/api/occupations",
      expect.objectContaining({ active_only: true }),
    );
  });

  it("disables a source that is not configured, and says why", async () => {
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);

    expect(
      await screen.findByText(/Credentials are not configured/),
    ).toBeInTheDocument();
  });

  it("does not offer a source that has no adapter at all", async () => {
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    // Offering it would queue work nothing can run.
    expect(
      screen.queryByText(/Community message boards/),
    ).not.toBeInTheDocument();
  });

  it("says so when no source is configured at all", async () => {
    vi.mocked(api.get).mockImplementation(
      formRoutes({
        "/api/sources": SOURCES.map((s) => ({
          ...s,
          available: false,
          configured: false,
        })),
      }),
    );

    renderWithProviders(<DiscoveryForm />);

    expect(
      await screen.findByText(/No source is configured/i),
    ).toBeInTheDocument();
  });

  it("sends the chosen target and goes to the run", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());
    vi.mocked(api.post).mockResolvedValue([{ ...JOB, id: 42 }]);

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    await user.click(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    );
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /start discovery/i }));

    await waitFor(() =>
      expect(vi.mocked(api.post)).toHaveBeenCalledWith(
        "/api/discovery/start",
        expect.objectContaining({
          occupation_ids: [1],
          sources: ["search_engine"],
        }),
      ),
    );
    expect(push).toHaveBeenCalledWith("/discovery/42");
  });

  it("launches one run per occupation and goes to the history", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());
    vi.mocked(api.post).mockResolvedValue([
      { ...JOB, id: 42 },
      { ...JOB, id: 43, occupation_id: 2, occupation_name: "Nursing Assistant" },
    ]);

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    await user.click(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    );
    await user.click(screen.getByRole("option", { name: /Nursing Assistant/ }));
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /start discovery/i }));

    await waitFor(() =>
      expect(vi.mocked(api.post)).toHaveBeenCalledWith(
        "/api/discovery/start",
        expect.objectContaining({ occupation_ids: [1, 2] }),
      ),
    );
    // Several runs have no single page to watch, so the history is where the
    // operator can see all of them.
    expect(push).toHaveBeenCalledWith("/discovery/history");
  });

  it("keeps the ticks in the order the list presents them", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());
    vi.mocked(api.post).mockResolvedValue([{ ...JOB, id: 42 }]);

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    // Ticked in reverse: the budget split gives the remainder to the earliest
    // id, so the order must come from the list rather than from the clicks.
    await user.click(
      await screen.findByRole("option", { name: /Nursing Assistant/ }),
    );
    await user.click(screen.getByRole("option", { name: /Warehouse Worker/ }));
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /start discovery/i }));

    await waitFor(() =>
      expect(vi.mocked(api.post)).toHaveBeenCalledWith(
        "/api/discovery/start",
        expect.objectContaining({ occupation_ids: [1, 2] }),
      ),
    );
  });

  it("un-ticks an occupation from its badge, without reopening the list", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    await user.click(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    );
    await user.click(screen.getByRole("option", { name: /Nursing Assistant/ }));
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: /Remove Warehouse/i }));

    expect(
      screen.queryByRole("button", { name: /Remove Warehouse/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Remove Nursing/i }),
    ).toBeInTheDocument();
  });

  it("says the budget is shared once more than one is chosen", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);

    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    await user.click(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    );
    // One occupation spends the whole budget, so there is nothing to explain.
    expect(screen.queryByText(/Shared across/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("option", { name: /Nursing Assistant/ }));
    // Two runs do not double the spend, and that is worth saying before launch.
    expect(
      await screen.findByText(/Shared across 2 runs/i),
    ).toBeInTheDocument();
  });

  it("surfaces the server's reason when a launch is refused", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());
    vi.mocked(api.post).mockRejectedValue(
      new ApiError(409, "Warehouse Worker is inactive.", "conflict"),
    );

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);
    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    await user.click(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    );
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /start discovery/i }));

    expect(await screen.findByText(/is inactive/)).toBeInTheDocument();
    expect(push).not.toHaveBeenCalledWith(
      expect.stringContaining("/discovery/"),
    );
  });

  it("rejects a query budget outside what the API accepts", async () => {
    const user = userEvent.setup();
    vi.mocked(api.get).mockImplementation(formRoutes());

    renderWithProviders(<DiscoveryForm />);
    await screen.findByText(/Search API/);
    await user.click(screen.getByRole("combobox", { name: /occupation/i }));
    await user.click(
      await screen.findByRole("option", { name: /Warehouse Worker/ }),
    );
    await user.keyboard("{Escape}");

    const budget = screen.getByLabelText(/maximum queries/i);
    await user.clear(budget);
    await user.type(budget, "9999");

    // Better to refuse here than to spend a round trip learning the same thing.
    expect(
      screen.getByRole("button", { name: /start discovery/i }),
    ).toBeDisabled();
  });
});

describe("job progress", () => {
  it("shows where the pipeline narrowed", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/discovery/jobs/7": JOB }),
    );

    renderWithProviders(<JobProgress jobId={7} />);

    // The funnel is the point: which stage lost the candidates.
    expect(await screen.findByText("Queries")).toBeInTheDocument();
    expect(screen.getByText("Invites")).toBeInTheDocument();
    expect(screen.getByText("Relevant")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
  });

  it("reports progress against the whole budget", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/discovery/jobs/7": JOB }),
    );

    renderWithProviders(<JobProgress jobId={7} />);

    expect(await screen.findByText(/4 \/ 10 queries/)).toBeInTheDocument();
  });

  it("offers a stop while the run is live", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/discovery/jobs/7": JOB }),
    );

    renderWithProviders(<JobProgress jobId={7} />);

    expect(
      await screen.findByRole("button", { name: /^stop$/i }),
    ).toBeInTheDocument();
  });

  it("withdraws the stop once the run has finished", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/discovery/jobs/7": {
          ...JOB,
          status: "completed",
          is_terminal: true,
          progress: 100,
        },
      }),
    );

    renderWithProviders(<JobProgress jobId={7} />);
    await screen.findByText(/Completed/i);

    expect(
      screen.queryByRole("button", { name: /^stop$/i }),
    ).not.toBeInTheDocument();
  });

  it("explains a job that could not be loaded", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/discovery/jobs/7": new ApiError(
          404,
          "No discovery job with id 7.",
          "not_found",
        ),
      }),
    );

    renderWithProviders(<JobProgress jobId={7} />);

    expect(await screen.findByText(/Unable to load/i)).toBeInTheDocument();
  });

  it("shows a placeholder before the first response", () => {
    vi.mocked(api.get).mockImplementation(() => pending() as Promise<unknown>);

    const { container } = renderWithProviders(<JobProgress jobId={7} />);

    expect(
      container.querySelectorAll('[data-slot="skeleton"]').length,
    ).toBeGreaterThan(0);
  });
});
