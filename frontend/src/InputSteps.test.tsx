// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { LandingStep } from "./InputSteps";

afterEach(cleanup);

it("preserves oversized input and gates advancing by the normalized code point count", () => {
  const prepareDocument = vi.fn();
  const atLimit = "😀".repeat(11_999) + "e\u0301";
  function Landing() {
    const [draftText, setDraftText] = useState("");
    return <LandingStep draftText={draftText} setDraftText={setDraftText} busy={false}
      prepareDocument={prepareDocument} loadRecorded={vi.fn()} />;
  }
  render(<Landing />);
  const input = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Sensitive document" });
  const advance = screen.getByRole<HTMLButtonElement>("button", { name: "Find identifiers" });

  fireEvent.change(input, { target: { value: atLimit + "z" } });
  expect(input.value === atLimit + "z").toBe(true);
  expect(screen.getByText(/12,001 \/ 12,000/)).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toMatch(/shorten/i);
  expect(advance.disabled).toBe(true);
  fireEvent.click(advance);
  expect(prepareDocument).not.toHaveBeenCalled();

  fireEvent.change(input, { target: { value: atLimit } });
  expect(input.value === atLimit).toBe(true);
  expect(screen.getByText(/12,000 \/ 12,000/)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(advance.disabled).toBe(false);
});
