import { pokeTarget } from "@/features/conversation/commands";

describe("/poke with a name (ADR 048)", () => {
  it("picks the second partner, the first, or nobody", () => {
    expect(pokeTarget("", "健太", "花子")).toBeUndefined();
    expect(pokeTarget("花子", "健太", "花子")).toBe("second");
    expect(pokeTarget(" 花子さん ", "健太", "花子")).toBe("second");
    expect(pokeTarget("健太くん", "健太", "花子")).toBe("partner");
    expect(pokeTarget("太郎", "健太", "花子")).toBeNull();
    // A stranger whose name is not known yet cannot be named; one partner: no second.
    expect(pokeTarget("健太", null, "花子")).toBeNull();
    expect(pokeTarget("花子", "健太", null)).toBeNull();
  });
});
