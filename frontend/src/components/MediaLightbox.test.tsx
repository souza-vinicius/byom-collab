import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MediaLightbox } from "./MediaLightbox";

describe("MediaLightbox", () => {
  it("fecha ao pressionar Escape", () => {
    const onClose = vi.fn();
    render(
      <MediaLightbox url="/api/artifacts/1/content" caption="Teste" onClose={onClose} />,
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
