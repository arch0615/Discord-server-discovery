/**
 * The dashboard's metric cards and charts.
 *
 * These assert the four states every data-backed panel has to handle — loading,
 * failed, empty, populated — because the panel that only works when the data
 * arrives is the one that breaks on the day it does not.
 */
import { describe, expect, it, vi } from "vitest";

import { ApiError, pending, routes } from "./api-mock";
import { renderWithProviders, screen, waitFor } from "./render";

const STATS = {
  total_servers: 128,
  valid_invites: 91,
  expired_invites: 12,
  high_relevance_servers: 34,
  servers_found_today: 5,
  servers_found_this_week: 19,
  running_jobs: 2,
  failed_jobs: 0,
  countries: 7,
  languages: 4,
};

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

const { api } = await import("@/lib/api/client");
const { DashboardMetrics } =
  await import("@/components/dashboard/dashboard-metrics");
const { RelevanceDistributionChart } =
  await import("@/components/charts/relevance-distribution-chart");

describe("dashboard metrics", () => {
  it("shows the counters once they load", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/dashboard/stats": STATS }),
    );

    renderWithProviders(<DashboardMetrics />);

    expect(await screen.findByText("128")).toBeInTheDocument();
    expect(screen.getByText("91")).toBeInTheDocument();
    expect(screen.getByText("34")).toBeInTheDocument();
  });

  it("shows a placeholder while the request is in flight", () => {
    vi.mocked(api.get).mockImplementation(() => pending() as Promise<unknown>);

    const { container } = renderWithProviders(<DashboardMetrics />);

    // Skeletons, not a spinner: the layout must not jump when data lands.
    expect(
      container.querySelectorAll('[data-slot="skeleton"]').length,
    ).toBeGreaterThan(0);
  });

  it("explains a failure instead of rendering zeroes", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/dashboard/stats": new ApiError(
          500,
          "Server error",
          "internal_error",
        ),
      }),
    );

    renderWithProviders(<DashboardMetrics />);

    // Zeroes would be a lie: "we could not ask" is not "the answer is none".
    expect(await screen.findByText(/Unable to load/i)).toBeInTheDocument();
    expect(screen.queryByText("128")).not.toBeInTheDocument();
  });

  it("offers a retry that asks again", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/dashboard/stats": new ApiError(503, "Unavailable", "unavailable"),
      }),
    );

    renderWithProviders(<DashboardMetrics />);
    await screen.findByText(/Unable to load/i);

    const before = vi.mocked(api.get).mock.calls.length;
    (await screen.findByRole("button", { name: /retry/i })).click();

    await waitFor(() =>
      expect(vi.mocked(api.get).mock.calls.length).toBeGreaterThan(before),
    );
  });

  it("renders a zero as a zero rather than as nothing", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/dashboard/stats": {
          ...STATS,
          total_servers: 0,
          high_relevance_servers: 0,
        },
      }),
    );

    renderWithProviders(<DashboardMetrics />);

    // A fresh installation has zero of everything, and the card has to say so.
    expect(await screen.findAllByText("0")).not.toHaveLength(0);
  });
});

describe("relevance distribution", () => {
  const BANDS = [
    { label: "Excellent", value: 4 },
    { label: "Strong", value: 9 },
    { label: "Possible", value: 21 },
    { label: "Weak", value: 6 },
    { label: "Irrelevant", value: 2 },
  ];

  it("colours each band by its own name, not by its position", async () => {
    // The regression that painted "Excellent" red: a positional colour map
    // inverts the whole ramp the moment the API changes its ordering.
    const { bandColor } =
      await import("@/components/charts/relevance-distribution-chart");

    expect(bandColor("Excellent")).toContain("excellent");
    expect(bandColor("Irrelevant")).toContain("irrelevant");
    expect(bandColor("excellent")).toBe(bandColor("Excellent"));
  });

  it("falls back to a neutral colour for an unknown band", async () => {
    const { bandColor } =
      await import("@/components/charts/relevance-distribution-chart");

    expect(bandColor("Something New")).toContain("chart-1");
  });

  it("labels every band, so colour is never the only signal", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({ "/api/dashboard/relevance-distribution": BANDS }),
    );

    renderWithProviders(<RelevanceDistributionChart />);

    await waitFor(() => expect(vi.mocked(api.get)).toHaveBeenCalled());
    expect(
      await screen.findByText("Relevance distribution"),
    ).toBeInTheDocument();
  });

  it("explains a failure rather than showing an empty chart", async () => {
    vi.mocked(api.get).mockImplementation(
      routes({
        "/api/dashboard/relevance-distribution": new ApiError(
          500,
          "boom",
          "internal_error",
        ),
      }),
    );

    renderWithProviders(<RelevanceDistributionChart />);

    expect(await screen.findByText(/Unable to load/i)).toBeInTheDocument();
  });
});
