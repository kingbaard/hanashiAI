import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AppearanceForm } from "@/features/profile/AppearanceForm";
import { THEME_SCRIPT } from "@/lib/themeScript";

const theme = () => document.documentElement.getAttribute("data-theme");
const runScript = () => new Function(THEME_SCRIPT)();

describe("theme", () => {
  afterEach(() => document.documentElement.removeAttribute("data-theme"));

  it("follows the device until a theme is chosen, and keeps the choice", async () => {
    const user = userEvent.setup();
    render(<AppearanceForm />);
    expect(screen.getByRole("radio", { name: "Same as device" })).toBeChecked();
    expect(theme()).toBeNull();

    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(theme()).toBe("dark");
    document.documentElement.removeAttribute("data-theme"); // a new page load
    runScript();
    expect(theme()).toBe("dark");

    await user.click(screen.getByRole("radio", { name: "Same as device" }));
    expect(theme()).toBeNull();
    runScript();
    expect(theme()).toBeNull();
  });

  it("ignores an unknown saved value", () => {
    window.localStorage.setItem("hanashi.theme", "neon");
    runScript();
    expect(theme()).toBeNull();
  });
});
