import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PlaceArt, placeKind } from "@/components/ui/PlaceArt";

const at = (ja: string, en: string) => placeKind({ ja, en });

describe("the backdrop behind the robot", () => {
  it("matches a place by its English or Japanese name, most specific first", () => {
    expect(at("駅前のカフェ", "Café by the station")).toBe("station");
    expect(at("喫茶店", "Coffee shop")).toBe("cafe");
    expect(at("病院の待合室", "Hospital waiting room")).toBe("hospital");
    expect(at("ラーメン屋", "Ramen shop")).toBe("restaurant");
    expect(at("山小屋", "Mountain hut")).toBe("mountain");
    expect(at("自宅", "Home")).toBe("home");
    expect(at("神社", "Shrine")).toBe("shrine");
    expect(at("ゲームセンター", "Arcade")).toBe("nightlife");
    expect(at("宇宙船", "Spaceship")).toBe("space");
    expect(at("川沿いの道", "A path along the river")).toBe("park");
    expect(at("どこか", "Somewhere")).toBeNull();
    expect(placeKind(null)).toBeNull();
  });

  it("keeps the scenario's art when the place is unknown, and is hidden from screen readers", () => {
    const { container, rerender } = render(<PlaceArt place={null} scenario="restaurant" />);
    expect(container.querySelector("svg")?.dataset.place).toBeUndefined();
    rerender(<PlaceArt place={{ ja: "公園", en: "Park" }} scenario="restaurant" />);
    const svg = container.querySelector("svg");
    expect(svg?.dataset.place).toBe("park");
    expect(svg?.getAttribute("aria-hidden")).toBe("true");
  });
});
