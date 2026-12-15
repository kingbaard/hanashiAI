import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PreferencesForm } from "@/features/profile/PreferencesForm";
import { ME, mockApi } from "./apiMock";

describe("PreferencesForm", () => {
  it("loads, edits and saves preferences", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => ({ status: 200, body: ME }),
      "PATCH /api/v1/me/preferences": (body) => ({
        status: 200,
        body: { ...ME, preferences: body },
      }),
    });
    const user = userEvent.setup();
    render(<PreferencesForm />);

    const level = await screen.findByRole("combobox", { name: "Skill level" });
    const save = screen.getByRole("button", { name: "Save preferences" });
    expect(level).toHaveValue("beginner");
    expect(save).toBeDisabled(); // nothing changed yet

    await user.selectOptions(level, "intermediate");
    await user.click(screen.getByRole("checkbox", { name: /Show furigana/ }));
    await user.click(save);

    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      explanation_language: "en",
      skill_level: "intermediate",
      display: { furigana: false },
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Preferences saved");
    expect(save).toBeDisabled();
  });

  it("offers a thinking partner only where the server can think", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => ({ status: 200, body: { ...ME, partner_thinking_available: true } }),
      "PATCH /api/v1/me/preferences": (body) => ({
        status: 200,
        body: { ...ME, partner_thinking_available: true, preferences: body },
      }),
    });
    const user = userEvent.setup();
    render(<PreferencesForm />);
    const think = await screen.findByRole("checkbox", { name: /think before replying/ });
    expect(think).toBeEnabled();
    expect(think).toHaveAccessibleDescription(/Slower/);
    await user.click(think);
    await user.click(screen.getByRole("button", { name: "Save preferences" }));
    expect(calls.find((c) => c.method === "PATCH")?.body).toMatchObject({ partner_thinks: true });
    expect(await screen.findByRole("status")).toHaveTextContent("from the next reply");
  });

  it("shows the thinking option as unavailable when the server cannot think", async () => {
    mockApi({ "GET /api/v1/me": () => ({ status: 200, body: ME }) });
    render(<PreferencesForm />);
    const think = await screen.findByRole("checkbox", { name: /think before replying/ });
    expect(think).toBeDisabled();
    expect(think).toHaveAccessibleDescription(/Not available/);
  });

  it("reports a load failure", async () => {
    mockApi({
      "GET /api/v1/me": () => ({
        status: 503,
        body: { error: { code: "not_ready", message: "demo user is missing" } },
      }),
    });
    render(<PreferencesForm />);
    expect(await screen.findByRole("status")).toHaveTextContent("demo user is missing");
  });
});
