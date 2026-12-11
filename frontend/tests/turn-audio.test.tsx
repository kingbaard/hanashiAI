import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TurnAudio } from "@/features/conversation/TurnAudio";

const LABEL = "AI reply audio, turn 2";

describe("TurnAudio", () => {
  it("plays and pauses, and reports both", async () => {
    const onPlaying = vi.fn();
    const user = userEvent.setup();
    render(<TurnAudio src="/a.wav" label={LABEL} onPlaying={onPlaying} />);
    await user.click(screen.getByRole("button", { name: `Play: ${LABEL}` }));
    expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled();
    fireEvent.play(screen.getByLabelText(LABEL));
    expect(onPlaying).toHaveBeenLastCalledWith(true);
    expect(screen.getByRole("button", { name: `Pause: ${LABEL}` })).toBeInTheDocument();
    fireEvent.ended(screen.getByLabelText(LABEL));
    expect(onPlaying).toHaveBeenLastCalledWith(false);
  });

  it("reports that it stopped when it disappears while playing", () => {
    const onPlaying = vi.fn();
    const { unmount } = render(<TurnAudio src="/a.wav" label={LABEL} onPlaying={onPlaying} />);
    fireEvent.play(screen.getByLabelText(LABEL));
    unmount();
    expect(onPlaying).toHaveBeenLastCalledWith(false);
  });

  it("says so when a recording cannot be played", async () => {
    vi.mocked(window.HTMLMediaElement.prototype.play).mockRejectedValueOnce(new Error("gone"));
    render(<TurnAudio src="/a.wav" label={LABEL} onPlaying={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: `Play: ${LABEL}` }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not play");
  });
});
