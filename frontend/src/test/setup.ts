import "@testing-library/jest-dom/vitest";

// jsdom has no canvas backend; the LED renderer handles a null context.
HTMLCanvasElement.prototype.getContext = (() => null) as unknown as HTMLCanvasElement["getContext"];
