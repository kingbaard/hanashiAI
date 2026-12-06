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
