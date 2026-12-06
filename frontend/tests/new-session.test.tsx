import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";
import { SCENARIOS, mockApi, session } from "./apiMock";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

describe("NewSessionForm", () => {
  beforeEach(() => push.mockReset());

  it("offers only the registers of the selected scenario", async () => {
    mockApi({ "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }) });
    const user = userEvent.setup();
    render(<NewSessionForm />);

    const register = await screen.findByRole("combobox", { name: "Register" });
    expect(screen.getByRole("radio", { name: /Free conversation/ })).toBeChecked();
    expect(register).toHaveValue("casual");

    await user.click(screen.getByRole("radio", { name: /Restaurant roleplay/ }));
    expect(register).toHaveValue("polite");
    expect(register).toBeDisabled();

    await user.click(screen.getByRole("radio", { name: /Work \/ school/ }));
    expect(register).toBeEnabled();
    expect([...(register as HTMLSelectElement).options].map((o) => o.value)).toEqual([
      "polite",
      "formal",
    ]);
  });

  it("is keyboard operable and creates the session, then navigates to it", async () => {
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({
        status: 201,
        body: session({ scenario: "work_school", register: "formal" }),
      }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    await screen.findByRole("combobox", { name: "Register" });

    screen.getByRole("radio", { name: /Work \/ school/ }).focus();
    await user.keyboard(" ");
    await user.selectOptions(screen.getByRole("combobox", { name: "Register" }), "formal");
    screen.getByRole("button", { name: "Start session" }).focus();
    await user.keyboard("{Enter}");

    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({ scenario: "work_school", register: "formal" });
    expect(push).toHaveBeenCalledWith("/sessions/11111111-1111-4111-8111-111111111111");
  });

  it("shows the server's error message when creation fails", async () => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({
        status: 403,
        body: { error: { code: "origin_not_allowed", message: "request origin is not allowed" } },
      }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    await user.click(await screen.findByRole("button", { name: "Start session" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("request origin is not allowed");
    expect(push).not.toHaveBeenCalled();
  });
});
