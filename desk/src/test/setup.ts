import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without globals, so RTL cannot register its own cleanup.
afterEach(cleanup);

// jsdom draws nothing: the map then stays blank and the panel works alone.
HTMLCanvasElement.prototype.getContext = () => null;
