import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest does not expose afterEach globally by default, so RTL's automatic
// cleanup hook is not registered. Keep every test's DOM and tab state isolated.
afterEach(() => {
  cleanup();
  window.sessionStorage.clear();
});
