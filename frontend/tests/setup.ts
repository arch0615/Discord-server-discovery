/**
 * Test environment setup.
 *
 * jsdom implements the DOM but not the browser APIs that a modern component
 * library reaches for. Each stub below exists because a real component broke
 * without it, not pre-emptively.
 */
import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// React Testing Library does not unmount between tests on its own when
// globals are enabled, and a leaked tree makes the next test's queries
// ambiguous rather than failing outright.
afterEach(() => {
  cleanup();
});

// Radix primitives measure and observe their triggers; jsdom has neither API.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal("ResizeObserver", ResizeObserverStub);

class IntersectionObserverStub {
  root = null;
  rootMargin = "";
  thresholds: readonly number[] = [];
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords(): [] {
    return [];
  }
}
vi.stubGlobal("IntersectionObserver", IntersectionObserverStub);

// Used by Radix's popper positioning and by the select's scroll buttons.
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}
if (!Element.prototype.hasPointerCapture) {
  Element.prototype.hasPointerCapture = () => false;
}
if (!Element.prototype.setPointerCapture) {
  Element.prototype.setPointerCapture = () => {};
}
if (!Element.prototype.releasePointerCapture) {
  Element.prototype.releasePointerCapture = () => {};
}

// matchMedia backs the responsive helpers in the layout components.
vi.stubGlobal(
  "matchMedia",
  vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
);

// A download is an anchor click, and jsdom logs "Not implemented: navigation"
// for every one. The click still fires, so the code under test runs; only the
// navigation jsdom cannot perform is skipped.
const nativeAnchorClick = HTMLAnchorElement.prototype.click;
HTMLAnchorElement.prototype.click = function click(this: HTMLAnchorElement) {
  if (this.hasAttribute("download")) return;
  nativeAnchorClick.call(this);
};

// Object URLs back the same download path.
if (!URL.createObjectURL) {
  URL.createObjectURL = vi.fn(() => "blob:test");
  URL.revokeObjectURL = vi.fn();
}
